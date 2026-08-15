"""
任务流程
"""
import os
import re
from crewai import Task


def _read_bid_file(filepath: str) -> str:
    ext = os.path.splitext(filepath)[1].lower()
    if ext == '.txt':
        with open(filepath, 'r', encoding='utf-8') as f:
            return f.read()
    elif ext == '.docx':
        from docx import Document
        doc = Document(filepath)
        parts = []
        # 段落文本
        for p in doc.paragraphs:
            if p.text.strip():
                parts.append(p.text.strip())
        # 表格文本（评分标准经常在表格里）
        for table in doc.tables:
            for row in table.rows:
                row_text = ' | '.join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    parts.append(row_text)
        return '\n'.join(parts)
    elif ext == '.pdf':
        from pypdf import PdfReader
        reader = PdfReader(filepath)
        return '\n'.join(page.extract_text() or '' for page in reader.pages)
    elif ext == '.doc':
        import subprocess
        try:
            result = subprocess.run(['antiword', filepath], capture_output=True, text=True, timeout=30)
            if result.returncode == 0:
                return result.stdout
        except:
            pass
        raise RuntimeError("旧版.doc请另存为.docx")
    else:
        raise ValueError(f"不支持: {ext}")


def create_tasks(agents: dict, bid_document_path: str, kb=None) -> list[Task]:
    bid_content = _read_bid_file(bid_document_path)
    print(f"[-] 读取招标文件: {bid_document_path}")
    print(f"   已读取 {len(bid_content)} 字符")

    max_chars = 120000
    if len(bid_content) > max_chars:
        bid_content = bid_content[:max_chars]
        print(f"   [!] 内容过长，截取至 {max_chars} 字符")

    # 知识库
    kb_context = ""
    if kb:
        try:
            kb_stats = kb.stats()
            total = sum(kb_stats.values())
            if total > 0:
                kb_query = bid_content[:2000]
                kb_results = kb.search_all(kb_query, top_k=2)
                if any(len(v) > 0 for v in kb_results.values()):
                    kb_context = "\n\n【企业知识库匹配结果】\n"
                    for col_name, items in kb_results.items():
                        if items:
                            kb_context += f"### {col_name}\n"
                            for item in items[:2]:
                                kb_context += f"- {item['content'][:300]}...\n"
        except Exception as e:
            print(f"   [!] 知识库搜索异常: {e}")

    # 提取评标办法段落（给 Agent 1 精准读）
    scoring_section = ""
    for kw in ['评标办法', '评分办法', '评分标准', '评审标准', '技术部分评审', '详细评审']:
        idx = bid_content.find(kw)
        if idx >= 0:
            scoring_section += bid_content[max(0,idx-200):min(len(bid_content),idx+3000)] + "\n\n"
            idx2 = bid_content.find(kw, idx+100)
            if idx2 >= 0:
                scoring_section += bid_content[max(0,idx2-200):min(len(bid_content),idx2+3000)] + "\n\n"
    if not scoring_section:
        scoring_section = "(招标文件中未找到明确的评标办法章节，请从全文提取)"

    # ===== Task 1: 解析招标文件 =====
    task1_parse = Task(
        description=f"""请从以下招标文件中提取关键信息。

【第一部分：评分标准——你的第一个任务，也是最重要的任务】
以下是招标文件中"评标办法"相关段落的原文，请逐条提取评分标准，每条带分值：

{scoring_section}

请输出如下格式：
```
技术部分评分标准（满分XX分）：
（1）施工组织总设计 [XX分]
（2）项目实施要点 [XX分]
（3）工程进度计划与保证措施 [XX分]
（4）质量管理体系与措施 [XX分]
（5）安全管理体系与措施 [XX分]
（6）环境保护管理体系与措施 [XX分]
（7）资源配备计划 [XX分]
（8）项目管理机构配置 [XX分]
（9）其他需说明的内容 [XX分]

商务部分：XX分（权重XX%）
报价部分：XX分（权重XX%）
```

**【如果上述段落中找不到分值，请写明"招标文件未标注分值，但列出了以下评分项：..."】**

【第二部分：其他关键信息】
以下是招标文件前部（含项目信息/资质/废标条款等），请提取：
{bid_content[:30000]}
=== 后续内容已截断 ===

1. 项目基本信息：项目名称、**招标编号（必须从封面/投标须知前附表/招标公告提取）**、招标人、代理机构
2. 工程范围
3. 资质要求（逐条）
4. 技术规范（逐条列标准编号+名称）
5. 投标关键信息：截止时间/开标时间/保证金金额
6. 暗标判断——**只有招标文件明确出现"暗标""匿名评审""技术标不得出现投标人名称标识"字样时，才判断为暗标。否则写"非暗标"**。
7. 废标条款清单

【输出：纯文本。评分标准必须逐条带分值，这是最重要的。】""",
        expected_output="纯文本。包含完整的评分标准逐条分值、项目基本信息(含招标编号)、资质要求、废标条款",
        agent=agents["analyzer"],
        async_execution=False,
    )

    # ===== Task 2: 生成大纲 =====
    task2_outline = Task(
        description="""
从 Task 1 的解析结果中，提取招标文件要求的技术章节清单。每个章节标注分值和内容框架。

【暗标判断】
查看 Task 1 第6项的结果。只有 Task 1 明确判断为"暗标"时才标"暗标：是"。
Task 1 说"非暗标"→ 所有章节标"暗标：否"。
不确定 → 标"暗标：否"。

【输出——纯文本，列出全部技术章节】
格式：
## 技术标章节清单
### 一、[招标原文章节名] [XX分] [暗标：否]
内容要点：...
### 二、...
...
### 附表要求
附表一～六...
""",
        expected_output="招标文件要求的技术章节清单(全部章节+分值+内容要点)+附表要求",
        agent=agents["outliner"],
        context=[task1_parse],
        async_execution=False,
    )

    # ===== Task 3: 技术方案——逐章生成(由main.py循环调用,这里是汇总task) =====
    task3_tech = Task(
        description=f"""
你是施工技术专家。请按大纲生成技术标。
{kb_context}""",
        expected_output="技术标全文+进度JSON",
        agent=agents["tech_writer"],
        context=[task1_parse, task2_outline],
        async_execution=False,
    )

    # ===== Task 4: 商务 =====
    task4_biz = Task(
        description="""
生成商务标。报价处留空标红。承诺书不低于200字/份。
按招标文件格式顺序：投标函→法定代表人身份证明→授权委托书→资格审查资料→项目管理机构→商务偏离表→合同条款响应→7份承诺书
证件缺项标"【需补充】"。
""",
        expected_output="完整商务标",
        agent=agents["biz_writer"],
        context=[task1_parse, task3_tech],
        async_execution=False,
    )

    # ===== Task 5: 报价 =====
    task5_pricing = Task(
        description="给出成本估算+报价策略+不平衡报价+风险提示。仅建议，最终报价须人工确认。",
        expected_output="报价策略报告",
        agent=agents["pricing"],
        context=[task1_parse, task3_tech, task4_biz],
        async_execution=False,
    )

    # ===== Task 6: 审查 =====
    task6_qa = Task(
        description="""
检查生成的投标文件(技术方案+商务标)。
对照招标要求逐条：[OK]已满足 / [!]缺失 / [X]矛盾
一、技术章节全覆盖（招标X章→投标Y章→缺哪章）
二、评分点覆盖
三、承诺书完整性
四、废标风险
五、逻辑一致性
""",
        expected_output="投标文件审查报告",
        agent=agents["qa"],
        context=[task1_parse, task3_tech, task4_biz],
        async_execution=False,
    )

    return [task1_parse, task2_outline, task3_tech, task4_biz, task5_pricing, task6_qa]
