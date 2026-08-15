# 标书拆解Pro — 多Agent协作版

## 快速开始

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 配置 API Key
cp .env.example .env
# 编辑 .env，填入 DeepSeek API Key

# 3. 运行
python main.py "招标文件.pdf" --profession power
```

## 架构

```
main.py              # 入口
core/
  agents.py          # 6 Agent 定义 (通用框架)
  tasks.py           # 6 任务流程 (顺序执行)
professions/
  common.py          # 四专业共用清单 (四条铁律/15条废标点/递交规格)
  power/             # 电力工程专业模块
    __init__.py      # 专业上下文 + Agent注入 + 逐节生成提示词
    standards.py     # 规范库 + 废标红线
  building/          # 建筑工程专业模块
  municipal/         # 市政工程专业模块
  procurement/       # 政府采购专业模块 (货物/服务)
```

## 6 Agent 流程

1. **标书解析员** — 提取所有关键信息 + 评分细则
2. **大纲师** — 根据评分细则生成最大化得分大纲
3. **技术方案撰写** — 逐章生成技术标正文
4. **商务方案撰写** — 生成商务标配套内容
5. **报价策略师** — 报价策略 + 风险提示
6. **合规审查员** — 废标风险全面检查

## 专业模块

- `--profession power` — 电力工程（配网/输变电/变电站/配电室/光伏）
- `--profession building` — 建筑工程（房建/厂房/装饰装修/机电安装）
- `--profession municipal` — 市政工程（道路/排水管网/桥梁/交通工程）
- `--profession procurement` — 政府采购（货物/服务，技术响应文件）

每个专业模块注入：Agent上下文(domain/scope_items/domain_knowledge/biz_knowledge)、
逐节生成提示词(section_prompt)、废标审查清单(tender_checklist)。
