"""
电力工程专业模块
覆盖：配网架空线路、变电站/开闭所、电缆工程、配电室、光伏电站
"""
from .tender_checklist import (
    FOUR_IRON_RULES,
    UNIVERSAL_DISQUALIFICATIONS,
    HIDDEN_TRAPS,
    SUBMISSION_REQUIREMENTS,
    POWER_SPECIFIC_CHECKS,
    POWER_JUDGMENT_KEYWORDS,
)


def _get_power_cica_prompt() -> str:
    """从CICA库加载电力专业工艺参数"""
    try:
        from prompts.cica_construction import get_prompt
        # 合并架空线路+变电站+配电室的施工工艺
        parts = []
        for sub_type in ["架空线路", "变电站", "配电室"]:
            p = get_prompt("power", "construction_plan", sub_type=sub_type,
                          voltage_level="按招标文件", line_length="按招标文件",
                          pole_count="按招标文件", conductor_type="按招标文件",
                          pole_type="按招标文件", terrain="按招标文件",
                          duration="按招标文件", foundation_depth="按招标文件",
                          section_name="施工技术方案",
                          transformer_capacity="按招标文件",
                          outgoing_lines="按招标文件", location="按招标文件",
                          project_description="按招标文件")
            # 只取工艺参数部分（不取开头引言）
            if "【必须包含具体工艺参数】" in p:
                p = p[p.index("【必须包含具体工艺参数】"):]
            parts.append(f"## {sub_type}工艺参考\n{p[:1500]}")
        return "\n\n".join(parts)
    except Exception:
        return ""


def _get_full_checklist() -> str:
    """生成 Agent 6 的完整审查清单"""
    lines = []

    lines.append("=== 四条铁律 ===\n" + FOUR_IRON_RULES)

    lines.append("\n=== 15条通用废标点(逐条打✅/❌/⚠️) ===")
    for i, (item, location, keyword) in enumerate(UNIVERSAL_DISQUALIFICATIONS, 1):
        lines.append(f"{i}. {item} — 定位: {location} — 关键词: {keyword}")

    lines.append("\n=== 隐性门槛(最容易漏，重点盯) ===")
    for trap in HIDDEN_TRAPS:
        lines.append(f"- {trap}")

    lines.append("\n=== 投标文件递交规格(每份必对) ===")
    for req in SUBMISSION_REQUIREMENTS:
        lines.append(f"- {req}")

    lines.append("\n=== 电力工程特化废标/扣分项 ===")
    for item, location, consequence in POWER_SPECIFIC_CHECKS:
        lines.append(f"- [{consequence}] {item} — 定位: {location}")

    lines.append("\n=== 判词库(从招标文件扫这些关键词) ===")
    for category, words in POWER_JUDGMENT_KEYWORDS.items():
        lines.append(f"\n【{category}】")
        lines.append("、".join(words))

    return "\n".join(lines)

POWER_PROFESSION = {
    "domain": "电力工程（配网/输变电/变电站/配电室/光伏）",

    "scope_items": (
        "电压等级(10kV/35kV/110kV)、线路总长(km)、杆塔基数(基)、"
        "导线型号(JKLGYJ/JKLYJ/LGJ)、电缆型号及长度、"
        "变电站/开闭所/配电室规模(MVA)、主变台数及容量、"
        "是否有光伏/储能接入、地形比例(丘陵/山地/平地)、海拔高度"
    ),

    "agent_contexts": {
        "analyzer": {
            "backstory_extra": (
                "你对南网/国网配网工程的招标文件结构了如指掌。"
                "你特别关注：杆塔选型是否符合YNP-10K典设、导线截面是否匹配负荷、"
                "金具/铁附件在技术规范中的分类是否清晰、接地电阻目标值是否明确。"
            ),
        },

        "outliner": {
            "outline_template": (
                "【电力工程技术标标准结构】\n"
                "第一章 总体概述（工程概况、编制依据、重难点分析、施工目标）\n"
                "第二章 施工组织设计（总平面布置、项目部架构、施工力量部署）\n"
                "第三章 主要施工方案（基础/杆塔/架线/电缆/接地/交叉跨越/变电安装/配电室）\n"
                "第四章 质量管理（质保体系、WHS质量控制点、隐蔽验收、三级验收）\n"
                "第五章 安全管理（责任制、危险源辨识(触电/高处坠落/倒杆/机械伤害)、应急预案）\n"
                "第六章 环保与文明施工\n"
                "第七章 售后服务与质保\n"
                "注：根据招标文件评分细则调整章节权重，高分项扩展，低分项精简。"
            ),
        },

        "tech_writer": {
            "cica_prompt": _get_power_cica_prompt(),
            "domain_knowledge": (
                "【电力工程专业知识】\n"
                "- 杆塔施工：砼杆排焊/整体组立/分段吊装，抱杆型号选择\n"
                "- 架线施工：导线防磨措施、弧垂观测(等长法/角度法)、紧线施工\n"
                "- 电缆施工：电缆沟/排管/隧道敷设、接头制作、耐压试验\n"
                "- 变电施工：主变安装、GIS安装、二次接线、保护调试\n"
                "- 配电室：变压器安装、高低压开关柜安装、母线制作、接地网\n"
                "- 交叉跨越：电力线/公路/河流/通信线跨越专项方案\n"
                "- 接地：土壤电阻率、接地网形式、接地电阻目标值(≤4Ω/≤10Ω)\n"
                "- 试验：绝缘电阻测试、耐压试验、继保调试、接地电阻测试"
            ),
            "backstory_extra": (
                "你特别擅长写电力工程的专项施工方案——跨越施工、电缆接头、变电调试，"
                "这些是评标专家最看重的技术含量章节。"
            ),
        },

        "biz_writer": {
            "biz_knowledge": (
                "【电力工程商务要点】\n"
                "- 配电工程：电力建设工程预算定额或20kV及以下配电网工程定额\n"
                "- 主材价格：导线、电缆、变压器、开关柜需核实最新信息价\n"
                "- 安全文明施工费、规费按最新文件计取\n"
                "- 甲供/乙供材料区分：甲供材料只计安装费\n"
                "- 增值税率：建筑服务9%、设备销售13%\n"
                "- 承装(修、试)电力设施许可证级别必须满足"
            ),
        },

        "pricing": {
            "pricing_method": (
                "综合评估法（商务权重通常0.7-0.9，技术权重0.1-0.3）"
                "或经评审最低投标价法。"
                "配网工程常用综合评估法，报价接近评标基准价得分最高。"
            ),
        },

        "qa": {
            "standards_ref": (
                "电力工程核心规范：GB 50061-2025(架空线路)、GB 50217-2018(电缆)、"
                "GB 50059-2011(变电站)、GB 50797-2012(光伏)、"
                "DL/T 5220-2021(配网设计)、南方电网V5.0典设(YNP-10K)"
            ),
            "full_checklist": _get_full_checklist(),
        },
    },
}
