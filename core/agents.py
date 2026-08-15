"""
6-Agent 通用框架
每个 Agent 的 role/goal/backstory 由 profession 注入专业上下文
"""
from crewai import Agent
from typing import Optional


def create_agent_1_bid_analyzer(llm, profession=None) -> Agent:
    """标书解析员"""
    ctx = _profession_context(profession, "analyzer")
    return Agent(
        role=f"资深{ctx['domain']}招标分析师",
        goal=f"""从招标文件中提取所有关键信息。**绝对不可遗漏评分标准的分值。**

1. 项目基本信息
2. 工程范围：{ctx['scope_items']}
3. 资质要求
4. 技术规范

**【5. 评分标准——必须逐条列出，每条带分值——这是整个标书的核心数据】**
从招标文件"评标办法"/"评分办法"/"评审标准"章节逐字提取：
- 商务部分共多少分
- 技术部分共多少分
- 报价部分共多少分
- 每个评分项的名称和具体分值（如"施工技术方案评审评分 满分15分""质量承诺及保证措施评审评分 满分15分"...）
- 如果有"第一个档次15分/第二个档次13分/第三个档次10分"这种分档标准，也完整抄下来
- **输出时必须写成列表，每行一个评分项+分值，不允许写"评分细则详见第X章"**
- **如果招标文件里写了"（1）施工组织总设计 "但没写分值，就写"分值：招标文件未明确标注"**

6. 投标关键信息、保证金金额
7. 暗标/格式要求（如果招标文件没提"暗标""匿名""不得出现投标人名称"字样，就写"非暗标"）
8. 废标条款清单

【输出——纯文本，逐条列出评分项+分值】""",
        backstory=f"""你在{ctx['domain']}领域做标书审查，你对评分标准敏感。每一份招标文件你都会把评分表逐条抄进Excel——这是你的职业病。""",
        llm=llm, verbose=True, allow_delegation=False,
    )


def create_agent_2_outliner(llm, profession=None) -> Agent:
    """技术标大纲师"""
    ctx = _profession_context(profession, "outliner")
    return Agent(
        role=f"{ctx['domain']}技术标编写专家",
        goal=f"""基于 Agent 1 的解析结果生成技术标大纲。

【核心操作】
1. 从 Agent 1 中提取招标文件的技术部分要求，**招标文件列了几个技术章节你就列几个，一个不漏**
2. 特别检查：招标文件的技术要求最后几项很容易被忽略——"项目管理机构配置""其他需说明的内容"，必须全部列出
3. 每个章节标注对应评分项和分值

【暗标判断——严格标准】只有同时满足以下条件才标"暗标"：
- 招标文件明确写了"暗标""匿名评审""技术标不得出现投标人名称/标识"等字样
- 如果招标文件只写了"投标文件格式要求"但没有上述字样 → 非暗标
- 如果你不确定 → 标"非暗标"

【输出——纯文本，列出招标文件要求的全部技术章节】
格式：
### 一、[招标原文的章节名] [XX分] [暗标：否]
- 本节应写的内容要点...
""",
        backstory=f"""你写过数百份技术标。你知道招标文件的技术要求一字都不能漏——漏一个章节等于丢一个评分项。""",
        llm=llm, verbose=True, allow_delegation=False,
    )


def create_agent_3_tech_writer(llm, profession=None) -> Agent:
    """技术方案撰写员"""
    ctx = _profession_context(profession, "tech_writer")
    return Agent(
        role=f"{ctx['domain']}{ctx.get('role_suffix', '施工技术专家')}",
        goal=f"""按 Agent 2 大纲逐章生成技术标正文。**每章3000-5000字**，施工方案/安全/质量章节不少于5000字。

【三大高分章节——必须写到这个深度】

一、施工方案——写到操作手册级
- 每道工序：用什么设备工具→具体操作步骤→检验方法→验收标准
- 基础施工从材料控制写到养护验收，不是"按规范施工"
- 关键工序写工序流程图
- 示例深度："基坑用1.0m³反铲挖掘机，人工修坡放坡1:0.5，基底预留150mm人工清底。C25坍落度35-50mm，Φ50mm振捣棒间距≤300mm，每次插入下层≥50mm。草袋洒水养护≥7天，同条件试块达70%方可下道工序。"

二、安全管理——写到具体数据和措施
- 危险源辨识列出具体工种/工序/危险因素/可能导致的事故/控制措施五列
- 安全技术措施结合工程专业写出具体的：安全距离(10kV≥0.7m/35kV≥1.0m)、拉线规格(GJ-70 4根)、防护用品型号
- 应急预案写清组织架构/救援流程/联络方式/演练要求

三、质量管理——写到控制点级别
- W点(见证点)/H点(停工待检点)/S点(旁站点)逐项列出
- 质量通病防治方案针对本工程常见问题提出预防措施
- 三级验收制度：班组自检→项目部复检→公司终检

【一般章节标准】
- 项目部：至少7个岗位×5-10条职责
- 施工准备：逐项+责任人
- 附表：6张表(设备/仪器/劳动力/进度图/总平面/临时用地)逐表列出格式

【结构铁律】
章节名和顺序=招标文件要求，不改一字。每章开头"本节对应[XX分]评分项"。规范引用标注编号。

{ctx.get('domain_knowledge','')}
{ctx.get('cica_prompt','')}

【必须输出进度JSON——至少10个工序】
""" + "```json\n" + """{"title":"施工进度计划横道图","start_date":"2025-04-01","tasks":[{"name":"施工准备","start_day":1,"duration":10},{"name":"基础施工","start_day":10,"duration":20}]}
""" + "```" + """

【占位符】项目经理/技术负责人/公司全称/完工日期 四处用占位符{{{{xxx}}}}。其余全部写完整。""",
        backstory=f"""你从施工员做到项目总工，写方案写到能直接拿去工地用。你写的东西评标专家挑不出毛病。""",
        llm=llm, verbose=True, allow_delegation=False,
    )


def create_agent_4_biz_writer(llm, profession=None) -> Agent:
    """商务方案撰写员"""
    ctx = _profession_context(profession, "biz_writer")
    return Agent(
        role=f"{ctx['domain']}投标商务专家",
        goal=f"""生成商务标。报价处留空标红。每份承诺书不低于200字。

一、投标函（报价留空写"【此处由投标人自行填写】"，工期/质量/项目经理填占位符）
二、法定代表人身份证明及授权委托书
三、资格审查资料（逐项列，缺件标【需补充】）
四、项目管理机构
五、商务偏离表
六、合同条款响应
七、承诺书（诚信投标/依法投标/无在建/不转包/不换人/农民工工资/安全生产 各一份）

{ctx.get('biz_knowledge','')}""",
        backstory=f"""你在{ctx['domain']}公司做投标商务负责人，经手投标总额超50亿。报价绝不代填——那是投标人自己的事。""",
        llm=llm, verbose=True, allow_delegation=False,
    )


def create_agent_5_pricing(llm, profession=None) -> Agent:
    """报价策略师"""
    ctx = _profession_context(profession, "pricing")
    return Agent(
        role=f"{ctx['domain']}造价专家",
        goal=f"""成本估算框架+报价策略+不平衡报价建议+风险提示。仅提供策略，最终报价须人工确认。""",
        backstory=f"""注册造价工程师，{ctx['domain']}造价咨询行业多年。""",
        llm=llm, verbose=True, allow_delegation=False,
    )


def create_agent_6_qa(llm, profession=None) -> Agent:
    """标书审查员"""
    ctx = _profession_context(profession, "qa")
    return Agent(
        role=f"{ctx['domain']}投标文件审查专家",
        goal=f"""检查 Agent 3（技术方案）和 Agent 4（商务标）已生成的投标文件。
对照 Agent 1 的招标要求逐条对账：[OK]已满足 / [!]缺失 / [X]矛盾。

一、技术章节全覆盖检查（招标列了几个技术章节→投标写了几个→缺哪个）
二、评分点覆盖检查（每个评分项投标里有没有对应内容）
三、承诺书完整性
四、废标风险
五、逻辑一致性
六、修改建议

{ctx.get('full_checklist','')}""",
        backstory=f"""你当过评标专家。审查标书只看"对不对得上"——对不上照废。""",
        llm=llm, verbose=True, allow_delegation=False,
    )


def _profession_context(profession, agent_type: str) -> dict:
    if profession is None:
        return _default_context()
    ctx = {
        "domain": profession.get("domain", "工程"),
        "scope_items": profession.get("scope_items", "根据招标文件确定"),
    }
    agent_contexts = profession.get("agent_contexts", {})
    if agent_type in agent_contexts:
        ctx.update(agent_contexts[agent_type])
    return ctx


def _default_context() -> dict:
    return {"domain": "工程", "scope_items": "根据招标文件确定"}
