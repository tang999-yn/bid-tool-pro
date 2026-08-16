"""标书拆解Pro — 最简版"""
import streamlit as st
import os, tempfile, re, json
from datetime import datetime
from dotenv import load_dotenv
load_dotenv()

from crewai import Crew, Process, LLM, Task as CTask
from core.agents import create_agent_2_outliner, create_agent_4_biz_writer, create_agent_5_pricing, create_agent_6_qa
from core.tasks import _read_bid_file
from knowledge.engine import KnowledgeBase
from tools.export_word import markdown_to_docx
from tools.gantt_chart import generate_gantt_from_json

st.set_page_config(page_title="标书拆解Pro", layout="wide")
if "result" not in st.session_state: st.session_state.result = None
if "running" not in st.session_state: st.session_state.running = False

def step1_parse(bid_text, api_key):
    """直接使用网页版验证过的STEP1A_SYSTEM提示词"""
    from core.web_step1_prompt import WEB_STEP1_PROMPT
    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com/v1")
    resp = client.chat.completions.create(
        model="deepseek-v4-pro",
        messages=[{"role":"user","content":f"{WEB_STEP1_PROMPT}\n\n=== 招标文件内容 ===\n{bid_text[:80000]}"}],
        temperature=0.2, max_tokens=8192,
    )
    return resp.choices[0].message.content

def _extract_tasks(scope_text: str, api_key: str) -> list:
    """从项目施工范围自动拆解具体施工工序"""
    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com/v1")
    resp = client.chat.completions.create(
        model="deepseek-v4-pro",
        messages=[{"role":"user","content":f"""从以下项目施工范围中，拆解出具体的施工工序列表。每道工序作为独立的技术标章节。

{scope_text}

要求：
1. 按施工顺序排列
2. 每道工序名称具体明确（如"10kV架空线路基础施工"而非"基础施工"）
3. 返回纯文本，每行一个工序名称，用编号排列
4. 至少列出8道工序
5. 不要写"施工准备"这种通用项，要写具体工序"""}],
        temperature=0.2, max_tokens=1024)
    tasks = []
    for line in resp.choices[0].message.content.split('\n'):
        line = line.strip()
        # 去掉编号
        for pat in [r'^\d+[.、)]\s*', r'^[-*]\s*']:
            line = re.sub(pat, '', line)
        if len(line) > 3 and len(line) < 60:
            tasks.append(line)
    return tasks[:15] if tasks else ['基础施工', '杆塔组立', '架线施工', '电缆敷设', '设备安装', '接地施工', '交接试验', '系统联调', '竣工验收']


def extract_sections(bid_text, outline_text=""):
    """从招标文件原文搜技术部分章节——不依赖Agent2的输出格式"""
    secs = []
    # 搜'技术部分应包括以下内容'或'施工组织设计应包括以下内容'
    for kw in ['技术部分应包括以下内容', '施工组织设计应包括以下内容', '技术部分应包括']:
        idx = bid_text.find(kw)
        if idx > 0:
            chunk = bid_text[idx:idx+3000]
            # 提取 （1）XXX （2）XXX 格式
            for m in re.findall(r'[（(](\d+)[)）]\s*([^（(\n]+)', chunk):
                name = m[1].strip()
                if 4 < len(name) < 80 and name not in secs:
                    secs.append(name)
            if secs: break

    # 如果原文搜不到，从Agent2大纲中提取
    if not secs and outline_text:
        for m in re.findall(r'[（(]\d+[)）]\s*([^）\n]+)', outline_text):
            s = m.strip()
            if 4 < len(s) < 80 and s not in secs: secs.append(s)
        # 再尝试标题格式
        if not secs:
            for m in re.findall(r'#{1,3}\s+[一二三四五六七八九十\d]+[、.）]?\s*(.+)', outline_text):
                s = m.strip()
                if 4 < len(s) < 80 and s not in secs: secs.append(s)

    # 最后fallback：默认9个技术章节
    if not secs:
        secs = [
            '施工组织总设计', '项目实施要点', '工程进度计划与保证措施',
            '质量管理体系与措施', '安全管理体系与措施', '环境保护管理体系与措施',
            '资源配备计划', '项目管理机构配置', '其他需说明的内容'
        ]
    return secs[:10]

def gen_section(name, ctx, sc, api_key, i, n):
    """生成单个章节——深度版"""
    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com/v1")
    prompt = f"""你是电力工程施工技术专家，有15年一线经验。撰写技术标第{i+1}/{n}节。

【本节名称】{name}
【评分标准（逐条对照，每条必须覆盖）】{sc[:3000]}
【项目信息】{ctx[:2000]}

【篇幅要求】5000字以上，用三级标题（1. → 1.1 → 1.1.1）。

【施工方案类——评分标准：合理且能指导施工、措施具体有针对性、部署全面】
每道工序写完整：施工准备→设备机具（型号+数量）→操作步骤→技术参数→检验方法→验收标准→常见问题及处理措施。
设备写型号数量：16t汽车吊(QY16K)/5t卷扬机2台/Φ50mm振捣棒，不写"充足机械"。
工艺写数值：C25坍落度35-50mm/振捣间距≤300mm/养护≥7天/弧垂按设计值±2.5%。
施工部署：施工准备/工序安排/机械配置/劳动力/质量安全环保全写到。

【质量类——评分标准：质量承诺有具体违约责任、保证措施严格按规范且针对性强】
WHS控制点逐项列表(W/H/S)。5个以上通病防治+预防措施。三级验收完整写出。
检验标准清单逐条列标准编号+名称。承诺写"若XXX不达标，承担XXX责任"。

【安全类——评分标准：措施具体完整可行、合理先进、针对性好】
危险源辨识表(五列)。安全距离写数值(10kV≥0.7m/35kV≥1.0m)。应急预案含组织架构+演练。

【施工主要工序——评分标准：阐述明细全面合理、关键技术工艺深入表述、重点难点有解决方案】
每道工序完整写。关键技术工艺深入写。每个重点难点配2-3条具体措施。

【禁止】"充足""合适""按规范""详见附件""此处略"。不重复其他章节。

直接以章节标题开始正文。不要输出"好的""收到""以下是"等开头语，不要重复提示词内容，不要输出任何与本章无关的文字。"""
    r = client.chat.completions.create(model="deepseek-v4-pro", messages=[{"role":"user","content":prompt}], temperature=0.3, max_tokens=8192)
    content = r.choices[0].message.content
    # 清理可能的提示词残留
    for header in ['好的', '收到', '以下是根据', '根据您的要求', '以下是']:
        if content.startswith(header):
            idx = content.find('\n')
            if idx > 0: content = content[idx+1:].lstrip()
    return content

def extract_gantt(text):
    m = re.search(r'```json\s*\n(.*?)```', text, re.DOTALL)
    if m:
        raw = re.sub(r',\s*}','}',re.sub(r',\s*]',']',m.group(1).strip()))
        try: return json.loads(raw)
        except: pass
    return None

# ===== UI =====
st.title("📋 标书拆解Pro")
st.caption("Step 1: AI解析(含完整评分标准) → Step 2: 大纲 → Step 3: 逐节深度生成 → Step 4-6: 商务+报价+审查")

with st.sidebar:
    st.header("⚙️ 设置")
    api_key = st.text_input("DeepSeek API Key", value=os.getenv("DEEPSEEK_API_KEY",""), type="password", help="从 platform.deepseek.com 获取")
    st.divider()

    st.header("📚 企业知识库")
    kb = KnowledgeBase(); s = kb.stats()
    ck1, ck2 = st.columns(2)
    ck1.metric("总记录", sum(s.values()))
    ck2.metric("集合数", len([v for v in s.values() if v > 0]))
    with st.expander("📤 上传文档到知识库"):
        kf = st.file_uploader("选择文件（PDF/DOCX/TXT）", type=["pdf","docx","txt"], accept_multiple_files=True, key="kb")
        kc = st.selectbox("分类", ["bid_docs","tender_refs","qualifications","standards","templates"],
            format_func=lambda x:{"bid_docs":"历史标书/技术方案","tender_refs":"招标文件参考","qualifications":"资质/业绩/证书","standards":"规范标准","templates":"常用模板/承诺书"}[x], key="kb_cat")
        km = st.text_input("备注（可选）", placeholder="如：2024年楚雄10kV项目标书", key="kb_meta")
        if st.button("上传到知识库", use_container_width=True) and kf:
            for f in kf:
                s2 = f.name.rsplit(".",1)[-1]; t = tempfile.NamedTemporaryFile(delete=False, suffix=f".{s2}")
                t.write(f.getvalue()); kb.add_file(kc, t.name, {"note":km,"filename":f.name}); os.unlink(t.name)
            st.success(f"已上传 {len(kf)} 个文件"); st.rerun()
    if sum(s.values()) > 0:
        with st.expander("📊 知识库详情"):
            for cn, cc in s.items():
                if cc > 0:
                    lb = {"bid_docs":"历史标书","tender_refs":"招标文件","qualifications":"资质业绩","standards":"规范标准","templates":"模板"}.get(cn, cn)
                    st.caption(f"{lb}: {cc} 条记录")

    st.divider()
    st.header("🤖 6步流水线")
    for name, desc in [
        ("Step 1 标书解析", "AI解析招标文件+完整评分标准提取"),
        ("Step 2 技术标大纲", "提取技术章节清单+内容框架+附表"),
        ("Step 3 逐节生成", f"每节独立DeepSeek API调用(8192 token)"),
        ("Step 4 商务方案", "商务标+7份承诺书"),
        ("Step 5 报价策略", "报价策略+不平衡报价建议"),
        ("Step 6 合规审查", "废标风险检查+对标审查"),
    ]:
        st.info(f"**{name}**\n{desc}")
    st.caption("bid-tool-pro v0.2 | Power Engineering")

col1, col2 = st.columns([3,2])
with col1: uploaded_file = st.file_uploader("上传招标文件", type=["pdf","docx","txt","doc"])
with col2: st.write(""); st.write("")
run_btn = st.button("开始拆解", type="primary", use_container_width=True, disabled=st.session_state.running or not uploaded_file or not api_key)

if uploaded_file: st.info(f"已上传: {uploaded_file.name} ({uploaded_file.size/1024:.0f} KB)")

if run_btn and uploaded_file and api_key:
    st.session_state.running = True; st.session_state.result = None
    progress = st.progress(0, text="读取文件...")
    try:
        suffix = uploaded_file.name.rsplit(".",1)[-1]
        with tempfile.NamedTemporaryFile(delete=False, suffix=f".{suffix}") as tmp:
            tmp.write(uploaded_file.getvalue()); tmp_path = tmp.name
        bid_text = _read_bid_file(tmp_path)

        progress.progress(15, text="Step 1: 提取评分标准+AI解析...")
        # 提取评分标准
        from main import _extract_scoring
        scoring = ""
        try:
            scoring = _extract_scoring(bid_text, api_key)
        except Exception as e:
            scoring = f"(评分提取失败: {e})"
        # AI解析
        general = step1_parse(bid_text, api_key)
        # 删除AI里的评分段，用独立评分替换
        import re
        general = re.sub(r'四、评分标准.*?(?=五、|\Z)', '', general, flags=re.DOTALL)
        if scoring and len(scoring) > 100 and '15分' in scoring:
            project_ctx = f"# 评分标准\n\n{scoring}\n\n---\n\n# 招标文件解析\n\n{general}"
        elif scoring:
            project_ctx = f"# 评分标准 (提取不完整，请检查)\n\n{scoring}\n\n---\n\n# 招标文件解析\n\n{general}"
        else:
            project_ctx = f"# 评分标准提取失败，请重试\n\n---\n\n# 招标文件解析\n\n{general}"

        llm = LLM(model="deepseek/deepseek-v4-pro", api_key=api_key, temperature=0.3, max_tokens=8192)
        profession = None
        try:
            from professions.power import POWER_PROFESSION
            profession = POWER_PROFESSION
        except: pass

        progress.progress(30, text="Step 2: 技术标大纲...")
        agent2 = create_agent_2_outliner(llm, profession)
        t2 = CTask(description=f"生成技术标大纲+内容框架+附表:\n{project_ctx[:25000]}", expected_output="大纲", agent=agent2)
        c2 = Crew(agents=[agent2], tasks=[t2], process=Process.sequential, verbose=False); c2.kickoff()
        outline_text = str(t2.output.raw if hasattr(t2.output,'raw') else t2.output or "")

        progress.progress(40, text="Step 3: 逐章生成技术方案...")
        sections = extract_sections(bid_text, outline_text)
        # 评分部分
        scoring = ""
        si = project_ctx.find('评分标准')
        if si >= 0: scoring = project_ctx[si:si+5000]
        tech_parts = []
        for i, sec in enumerate(sections):
            progress.progress(40 + int(30 * i / max(len(sections),1)), text=f"Step 3: [{i+1}/{len(sections)}] {sec[:30]}...")
            # 知识库检索
            kb_hint = ""
            try:
                kb_results = kb.search(sec, "bid_docs", top_k=2)
                if kb_results:
                    kb_hint = "\n【企业知识库——历史类似项目技术方案】\n"
                    for r in kb_results: kb_hint += f"- {r['content'][:400]}...\n"
            except: pass
            prompt_ctx = project_ctx + kb_hint

            # 只对"施工技术方案""施工方案""项目实施要点"拆工序——不含大纲/主工序避免重复
            if any(kw == sec or kw in sec for kw in ['施工技术方案', '施工方案', '项目实施要点']) and \
               not any(kw in sec for kw in ['大纲', '主要工序', '施工工序']):
                tasks = _extract_tasks(project_ctx[:3000], api_key)
                sub_parts = []
                for j, t in enumerate(tasks):
                    progress.progress(40 + int(30 * (i + j/len(tasks)) / max(len(sections),1)),
                                    text=f"Step 3: [{i+1}.{j+1}] {t[:25]}...")
                    try: sub_parts.append(f"### {t}\n\n{gen_section(t, prompt_ctx, scoring, api_key, i*100+j, len(tasks))}\n")
                    except Exception as e: sub_parts.append(f"### {t}\n\n(失败: {e})\n")
                tech_parts.append(f"## {sec}\n\n" + "\n".join(sub_parts))
            else:
                try: tech_parts.append(f"## {sec}\n\n{gen_section(sec, prompt_ctx, scoring, api_key, i, len(sections))}\n")
                except Exception as e: tech_parts.append(f"## {sec}\n\n(失败: {e})\n")
        tech_body = "\n\n".join(tech_parts)

        progress.progress(75, text="Step 4-6: 商务+报价+审查...")
        summary = "\n".join([p[:400] for p in tech_parts[:5]])
        a4 = create_agent_4_biz_writer(llm, profession)
        a5 = create_agent_5_pricing(llm, profession)
        a6 = create_agent_6_qa(llm, profession)
        # 从知识库检索企业资质/人员证书/业绩
        biz_kb = ""
        try:
            for kw in ['营业执照', '资质证书', '安全生产许可证', '建造师', '职称证', '财务报表', '业绩']:
                r = kb.search(kw, "qualifications", top_k=1)
                if r: biz_kb += f"【{kw}】{r[0]['content'][:300]}\n"
            r = kb.search("投标函", "templates", top_k=1)
            if r: biz_kb += f"【投标函模板】{r[0]['content'][:300]}\n"
        except: pass
        if biz_kb: biz_kb = "【知识库已有材料——直接引用，不用标【需补充】】\n" + biz_kb
        t4 = CTask(description=f"商务标。报价留空标红。知识库已有的证件直接引用，缺的才标【需补充】。\n招标:{project_ctx[:4000]}\n{biz_kb}\n技术摘要:{summary}", expected_output="商务标", agent=a4)
        t5 = CTask(description=f"报价策略。仅建议。\n招标:{project_ctx[:3000]}", expected_output="报价策略", agent=a5)
        t6 = CTask(description=f"审查技术方案+商务标。[OK]/[!]缺失/[X]矛盾。\n招标:{project_ctx[:4000]}\n摘要:{summary}", expected_output="审查", agent=a6, context=[t4])
        c3 = Crew(agents=[a4,a5,a6], tasks=[t4,t5,t6], process=Process.sequential, verbose=False); c3.kickoff()

        parts = [f"# Step 1: 招标文件解析\n\n{project_ctx}",
                 f"---\n\n# Step 2: 技术标大纲\n\n{outline_text}",
                 f"---\n\n# Step 3: 技术方案({len(sections)}章节，每章独立8192 token)\n\n{tech_body}",
                 f"---\n\n# Step 4: 商务标\n\n{str(t4.output.raw if hasattr(t4.output,'raw') else t4.output or '')}",
                 f"---\n\n# Step 5: 报价策略\n\n{str(t5.output.raw if hasattr(t5.output,'raw') else t5.output or '')}",
                 f"---\n\n# Step 6: 合规审查\n\n{str(t6.output.raw if hasattr(t6.output,'raw') else t6.output or '')}"]
        result = "\n\n".join(parts)

        # Gantt
        gd = extract_gantt(tech_body)
        if not gd:
            gd = {"title":"施工进度计划","start_date":datetime.now().strftime("%Y-%m-%d"),"tasks":[
                {"name":"施工准备","start_day":1,"duration":10},{"name":"基础施工","start_day":10,"duration":20},
                {"name":"主体/杆塔","start_day":25,"duration":25},{"name":"架线/管线","start_day":45,"duration":25},
                {"name":"设备安装","start_day":55,"duration":20},{"name":"交接试验","start_day":68,"duration":15},
                {"name":"系统联调","start_day":80,"duration":10},{"name":"竣工验收","start_day":88,"duration":5,"milestone":"竣工"}]}
        try:
            os.makedirs("./output", exist_ok=True)
            gp = "./output/进度计划横道图.png"
            generate_gantt_from_json(json.dumps(gd, ensure_ascii=False), gp)
            with open(gp,'rb') as f: st.image(f.read(), caption="施工进度计划横道图")
        except: pass

        os.unlink(tmp_path)
        st.session_state.result = result
        progress.progress(100, text="完成!")
    except Exception as e: st.error(f"出错: {e}")
    finally: st.session_state.running = False

if st.session_state.result:
    st.divider()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    c1, c2 = st.columns(2)
    with c1: st.download_button("下载 Markdown", st.session_state.result, file_name=f"标书拆解Pro_{ts}.md", mime="text/markdown", use_container_width=True)
    with c2:
        try:
            tw = os.path.join(tempfile.gettempdir(), f"bid_{ts}.docx")
            markdown_to_docx(st.session_state.result, tw, "标书拆解Pro")
            with open(tw,'rb') as f: st.download_button("下载 Word", f.read(), file_name=f"标书拆解Pro_{ts}.docx", use_container_width=True)
        except: st.caption("Word失败")
    st.markdown(st.session_state.result)
