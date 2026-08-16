#!/usr/bin/env python3
"""标书拆解Pro — 三段流水线"""
import os, sys, json, re, argparse
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass
from datetime import datetime
from dotenv import load_dotenv
load_dotenv()

from crewai import Crew, Process, LLM, Task as CTask
from core.agents import *
from core.tasks import create_tasks
from knowledge.engine import KnowledgeBase
from tools.gantt_chart import generate_gantt_from_json
from tools.export_word import markdown_to_docx


# ====== Step 1: 直接从招标文件原文截取关键章节 ======
def _parse_bid_raw(bid_text: str, api_key: str) -> str:
    """从招标文件原文提取关键章节+AI解析——不靠AI找章节，直接搜原文"""
    parts = []

    # 1. 搜第三章 评标办法全文（跳过目录中的引用）
    ch3 = ""
    for start_kw in ['第三章  评标办法', '第三章 评标办法', '第三章评标办法', '评标办法（综合评估法）', '评标办法(综合评估法)']:
        idx = bid_text.find(start_kw)
        if idx > 5000:  # 跳过目录区（目录通常在文件前5000字内）
            end = bid_text.find('第四章', idx+100)
            if end < 0: end = min(idx+12000, len(bid_text))
            ch3 = bid_text[idx:end]
            break
    if ch3:
        parts.append(f"===== 第三章 评标办法（原文） =====\n{ch3[:8000]}")

    # 2. 搜技术部分要求
    tech_req = ""
    for kw in ['技术部分应包括', '技术部分应包括以下', '施工组织设计应包括', '投标文件技术部分', '技术标部分']:
        idx = bid_text.find(kw)
        if idx > 100:
            tech_req = bid_text[idx:idx+3000]
            break
    if tech_req:
        parts.append(f"\n===== 技术部分要求（原文） =====\n{tech_req}")

    # 3. 追加AI解析（网页版提示词）
    from core.web_step1_prompt import WEB_STEP1_PROMPT
    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com/v1")
    resp = client.chat.completions.create(
        model="deepseek-v4-pro",
        messages=[{"role":"user","content":f"{WEB_STEP1_PROMPT}\n\n=== 招标文件 ===\n{bid_text[:40000]}"}],
        temperature=0.2, max_tokens=8192,
    )
    parts.append(f"\n===== AI解析 =====\n{resp.choices[0].message.content}")

    return "\n\n".join(parts)


# ====== Scoring extraction ======
def _extract_scoring(bid_text: str, api_key: str) -> str:
    """直接从招标文件原文搜评分段落，单独调API提取"""
    scoring_lines = []
    for line in bid_text.split('\n'):
        if re.search(r'[（(]\d+[)）].*分|满分.*分|评分.*标准|评审.*分|第一个档次|第二个档次|第.*档|技术部分.*评审|商务部分.*评审', line):
            scoring_lines.append(line.strip())
    if not scoring_lines:
        idx = bid_text.find('评标办法')
        if idx > 0: scoring_lines = bid_text[idx:idx+5000].split('\n')
    if not scoring_lines: return ""
    ctx = '\n'.join(scoring_lines[:200])

    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com/v1")
    resp = client.chat.completions.create(
        model="deepseek-v4-pro",
        messages=[{"role":"user","content":f"""从以下招标文件片段逐条提取评分标准，每条带具体分值。

{ctx}

严格按此格式：
```
技术部分评分标准（满分XX分）：
（1）XXX [XX分] — 评审标准：...
（2）XXX [XX分] — ...
...
商务部分：XX分（权重XX%）
报价部分：XX分（权重XX%）
```
如果原文无分值，写"招标文件未标注具体分值，但列出以下评分项：..."。"""}],
        temperature=0.1, max_tokens=4096)
    return resp.choices[0].message.content


# ====== Section extraction ======
# 优先提取大纲中的 markdown 标题行（### 一、xxx / ## （1）xxx），
# 过滤评分说明类句子（含"附表/0分/否则/评分"的均非章节名）
_BAD_SECTION_RE = re.compile(r'附表|0分|评分|否则|应包含|的要求')


def _extract_sections(outline_text: str) -> list:
    sections = []
    # 1) markdown 标题行优先（Agent2 大纲的标准输出格式）
    for m in re.findall(r'^#{2,3}\s*[（(]?[一二三四五六七八九十\d]+[)）]?[、.．]?\s*([^\n]+)$', outline_text, re.M):
        name = re.sub(r'\[.*?\]', '', m.strip()).strip()
        if 5 < len(name) < 80 and not _BAD_SECTION_RE.search(name) and name not in sections:
            sections.append(name)
    if sections:
        return sections[:12]
    # 2) 纯文本标题行：行首 "一、xxx" 或 "（1）xxx"（整行即标题，含":"的说明行排除）
    for m in re.findall(r'^[（(]?[一二三四五六七八九十\d]+[)）]?[、.．]?\s*([^\n：:]{5,40})$', outline_text, re.M):
        name = re.sub(r'\[.*?\]', '', m.strip()).strip()
        if not _BAD_SECTION_RE.search(name) and name not in sections:
            sections.append(name)
    if sections:
        return sections[:12]
    # 3) 兜底：任意 markdown 标题
    for m in re.findall(r'^#{2,3}\s+([^\n]+)$', outline_text, re.M):
        name = re.sub(r'\[.*?\]', '', m.strip()).strip()
        if 5 < len(name) < 80 and not _BAD_SECTION_RE.search(name) and name not in sections:
            sections.append(name)
    return sections[:12]


# ====== Per-section generation ======
# 默认逐节生成提示词(电力版)，各专业用 profession["section_prompt"] 覆盖
# 占位符: {section_name} {section_index} {total} {scoring_hint} {project_context}
_POWER_SECTION_PROMPT = """你是电力工程施工技术专家，有15年一线经验。撰写技术标第{section_index}/{total}节。

【本节名称】{section_name}
【评分标准（逐条对照）】{scoring_hint}
【项目信息】{project_context}

【篇幅】施工方案/质量/安全(≥15分)：8000字以上。其他：5000字以上。三级标题(1.→1.1→1.1.1)。

【施工方案】每道工序操作手册级：设备型号数量→操作步骤→技术参数→检验方法→验收标准。设备写"16t汽车吊(QY16K)/5t卷扬机2台"，不写"充足"。施工部署全面覆盖。

【质量】质量承诺写具体违约责任。WHS控制点逐项列(W/H/S各≥3项)。5个以上通病防治。三级验收完整。检验标准清单逐条列标准编号。

【安全】危险源辨识五列表。安全距离写数值(10kV≥0.7m/35kV≥1.0m)。应急预案含组织架构+演练。安全措施费用标注。

【施工主要工序】每道工序完整：施工准备→设备→操作→参数→检验→验收。关键技术工艺深入写。每个难点配具体措施。

【其他】7岗位各5-10条职责。附表含名称/型号/数量/用途。禁止"充足""合适""按规范""详见附件""此处略"。

直接以章节标题开始正文。不要输出"好的""收到""以下是"等开头语，不要重复提示词内容。"""


def _gen_one_section(section_name: str, project_context: str, scoring_context: str, api_key: str, section_index: int, total: int, profession=None) -> str:
    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com/v1")

    # 从评分标准中找到本章对应的评分项
    scoring_hint = ""
    if scoring_context:
        for line in scoring_context.split('\n'):
            if any(kw in line for kw in [section_name[:4], section_name[:6]]):
                scoring_hint += line.strip() + "\n"
    if not scoring_hint:
        scoring_hint = "对照评分标准覆盖所有得分点"

    # 专业提示词：优先 profession 的 section_prompt，默认电力版
    template = _POWER_SECTION_PROMPT
    if profession and profession.get("section_prompt"):
        template = profession["section_prompt"]
    prompt = (template
              .replace("{section_name}", section_name)
              .replace("{section_index}", str(section_index + 1))
              .replace("{total}", str(total))
              .replace("{scoring_hint}", scoring_hint)
              .replace("{project_context}", project_context[:2000]))

    resp = client.chat.completions.create(
        model="deepseek-v4-pro",
        messages=[{"role":"user","content":prompt}],
        temperature=0.3, max_tokens=8192)
    content = resp.choices[0].message.content
    for header in ['好的', '收到', '以下是根据', '根据您的要求', '以下是']:
        if content.startswith(header):
            idx = content.find('\n')
            if idx > 0: content = content[idx+1:].lstrip()
    # 去重：AI 开头重复输出 "第X节/第X章 章节名" 标题时剥掉第一行
    first = content.split('\n', 1)[0].strip()
    if re.match(r'^#{1,3}\s*第?[一二三四五六七八九十\d]+[章节、.．]?', first) and section_name[:4] in first:
        rest = content.split('\n', 1)
        if len(rest) > 1 and rest[1].strip():
            content = rest[1].lstrip()
    return content


# ====== Gantt ======
def _extract_schedule_json(text: str):
    m = re.search(r'```json\s*\n(.*?)```', text, re.DOTALL)
    if m:
        raw = re.sub(r',\s*}', '}', re.sub(r',\s*]', ']', m.group(1).strip()))
        try: return json.loads(raw)
        except: pass


# ====== Helpers ======
def load_profession(name):
    if name == "power":
        from professions.power import POWER_PROFESSION
        return POWER_PROFESSION
    if name == "building":
        from professions.building import BUILDING_PROFESSION
        return BUILDING_PROFESSION
    if name == "municipal":
        from professions.municipal import MUNICIPAL_PROFESSION
        return MUNICIPAL_PROFESSION
    if name == "procurement":
        from professions.procurement import PROCUREMENT_PROFESSION
        return PROCUREMENT_PROFESSION
    return None

def get_llm():
    ds_key = os.getenv("DEEPSEEK_API_KEY")
    if ds_key:
        return LLM(model="deepseek/deepseek-v4-pro", api_key=ds_key, temperature=0.3, max_tokens=8192)
    print("[X] 请设置 DEEPSEEK_API_KEY"); sys.exit(1)


# ====== Main ======
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bid_file")
    parser.add_argument("--profession","-p",default="power", choices=["power","building","municipal","procurement"],
                        help="专业: power电力/building建筑/municipal市政/procurement政府采购(货物/服务)")
    parser.add_argument("--output","-o",default="./output")
    args = parser.parse_args()
    if not os.path.exists(args.bid_file): print("文件不存在"); sys.exit(1)

    print("="*60 + "\n  标书拆解Pro\n" + "="*60)
    profession = load_profession(args.profession)
    print(f"[i] 专业: {profession['domain'] if profession else '通用'}")
    llm = get_llm(); kb = KnowledgeBase()
    api_key = os.getenv("DEEPSEEK_API_KEY")

    # Phase 1: Agents 1+2
    print("\n[Phase 1] Agent 1+2")
    agents_all = {
        "analyzer": create_agent_1_bid_analyzer(llm, profession),
        "outliner": create_agent_2_outliner(llm, profession),
        "tech_writer": create_agent_3_tech_writer(llm, profession),
        "biz_writer": create_agent_4_biz_writer(llm, profession),
        "pricing": create_agent_5_pricing(llm, profession),
        "qa": create_agent_6_qa(llm, profession),
    }
    all_tasks = create_tasks(agents_all, args.bid_file, kb)
    tasks_12 = all_tasks[:2]
    c1 = Crew(agents=[agents_all["analyzer"],agents_all["outliner"]], tasks=tasks_12, process=Process.sequential, verbose=False)
    c1.kickoff()
    project_ctx = str(tasks_12[0].output.raw if hasattr(tasks_12[0],'output') else tasks_12[0].output or "")
    outline_text = str(tasks_12[1].output.raw if hasattr(tasks_12[1],'output') else tasks_12[1].output or "")

    # 独立提取评分
    from core.tasks import _read_bid_file
    scoring = _extract_scoring(_read_bid_file(args.bid_file), api_key)
    if scoring: project_ctx = f"【评分标准——独立提取】\n{scoring}\n\n【其他招标信息】\n{project_ctx}"

    # Phase 2: 逐节生成
    sections = _extract_sections(outline_text)
    print(f"\n[Phase 2] 逐节生成 {len(sections)} 个章节")
    tech_parts = []
    for i, sec in enumerate(sections):
        print(f"   [{i+1}/{len(sections)}] {sec[:40]}...")
        try: tech_parts.append(f"# {sec}\n\n{_gen_one_section(sec, project_ctx, scoring, api_key, i, len(sections), profession)}\n")
        except Exception as e: tech_parts.append(f"# {sec}\n\n(失败: {e})\n")
    tech_body = "\n\n".join(tech_parts)
    print(f"   [OK] {len(tech_body)} 字")

    # Phase 3: Agents 3+4+5+6
    print("\n[Phase 3] Agent 3+4+5+6")
    t3 = CTask(description=f"技术方案已逐节生成。直接输出:\n\n{tech_body[:50000]}", expected_output="技术方案", agent=agents_all["tech_writer"])
    t4 = CTask(description="生成商务标：投标函→法定代表人→授权书→资格审查→项目管理→偏离表→合同响应→7份承诺书。报价留空标红。证件缺项标【需补充】。", expected_output="商务标", agent=agents_all["biz_writer"], context=[tasks_12[0], t3])
    t5 = CTask(description="成本估算+报价策略+不平衡报价+风险提示。仅建议。", expected_output="报价策略", agent=agents_all["pricing"], context=[tasks_12[0], t3, t4])
    t6 = CTask(description="检查技术方案+商务标。对照招标要求逐条：[OK]/[!]缺失/[X]矛盾。章节覆盖/评分点/承诺书/废标风险/逻辑一致性。", expected_output="审查报告", agent=agents_all["qa"], context=[tasks_12[0], t3, t4])
    c2 = Crew(agents=[agents_all["tech_writer"],agents_all["biz_writer"],agents_all["pricing"],agents_all["qa"]], tasks=[t3,t4,t5,t6], process=Process.sequential, verbose=False)
    c2.kickoff()

    # 收集
    os.makedirs(args.output, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    p3a = [agents_all["biz_writer"], agents_all["pricing"], agents_all["qa"]]
    parts = [
        f"# Step 1: {agents_all['analyzer'].role}\n\n{project_ctx}\n\n---\n\n",
        f"# Step 2: {agents_all['outliner'].role}\n\n{outline_text}\n\n---\n\n",
        f"# Step 3: 技术方案（逐节生成 {len(sections)} 章节）\n\n{tech_body}\n\n---\n\n",
    ]
    for j, task in enumerate([t4, t5, t6]):
        raw = str(task.output.raw if hasattr(task.output,'raw') else task.output or "")
        parts.append(f"# Step {j+4}: {p3a[j].role}\n\n{raw}\n\n---\n\n")
    full_text = "".join(parts)
    out = os.path.join(args.output, f"bid_output_{ts}.md")
    with open(out,"w",encoding="utf-8") as f: f.write(full_text)

    # Gantt
    gd = _extract_schedule_json(tech_body)
    if not gd:
        gd = {"title":"施工进度计划","start_date":datetime.now().strftime("%Y-%m-%d"),"tasks":[
            {"name":"施工准备","start_day":1,"duration":10},{"name":"基础施工","start_day":10,"duration":20},
            {"name":"主体/杆塔","start_day":25,"duration":25},{"name":"架线/管线","start_day":45,"duration":25},
            {"name":"设备安装","start_day":55,"duration":20},{"name":"接地","start_day":30,"duration":35},
            {"name":"交接试验","start_day":68,"duration":15},{"name":"联调","start_day":80,"duration":10},
            {"name":"竣工验收","start_day":88,"duration":5,"milestone":"竣工"}]}
    try:
        gp = os.path.join(args.output,"进度计划横道图.png")
        generate_gantt_from_json(json.dumps(gd,ensure_ascii=False), gp)
        with open(out,"r+",encoding="utf-8") as f: c=f.read();f.seek(0);f.write(f"![甘特图](进度计划横道图.png)\n\n{c}")
        print(f"[OK] 甘特图: {gp}")
    except Exception as e: print(f"[!] 甘特图: {e}")

    try:
        wf = out.replace('.md','.docx'); markdown_to_docx(full_text, wf, "标书拆解Pro")
        print(f"[OK] Word: {wf}")
    except Exception as e: print(f"[!] Word: {e}")

    print(f"[OK] 完成: {out}")


if __name__ == "__main__":
    main()
