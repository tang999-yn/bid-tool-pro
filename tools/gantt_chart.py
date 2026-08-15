"""
施工进度甘特图自动生成
用法: python gantt_chart.py '{"tasks": [...]}' -o output.png
"""
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import matplotlib.dates as mdates
import matplotlib.font_manager as fm
from datetime import datetime, timedelta
import json
import sys
import os

# 设置中文字体 - Windows用SimHei
import platform
if platform.system() == 'Windows':
    _font_paths = [
        r'C:\Windows\Fonts\simhei.ttf',
        r'C:\Windows\Fonts\msyh.ttc',
    ]
    for _fp in _font_paths:
        if os.path.exists(_fp):
            _font = fm.FontProperties(fname=_fp)
            matplotlib.rcParams['font.sans-serif'] = [_font.get_name(), 'DejaVu Sans']
            matplotlib.rcParams['axes.unicode_minus'] = False
            break
    else:
        print("[!] 未找到中文字体，甘特图中文可能显示为方块")
else:
    for _fname in ['WenQuanYi Micro Hei', 'Noto Sans CJK SC', 'SimHei']:
        for _f in fm.findSystemFonts():
            if _fname.lower().replace(' ', '') in _f.lower().replace(' ', ''):
                matplotlib.rcParams['font.sans-serif'] = [fm.FontProperties(fname=_f).get_name(), 'DejaVu Sans']
                matplotlib.rcParams['axes.unicode_minus'] = False
                break
        else: continue
        break


def parse_schedule(schedule_data: dict) -> list:
    """
    解析Agent 3生成的进度计划，返回任务列表
    schedule_data: {"start_date": "2025-04-01", "tasks": [{"name":"基础施工", "start_day":1, "duration":20}, ...]}
    """
    tasks = schedule_data.get("tasks", [])
    start_date = datetime.strptime(schedule_data.get("start_date", "2025-01-01"), "%Y-%m-%d")
    return tasks, start_date


def generate_gantt(schedule_data: dict, output_path: str, title: str = "施工进度计划横道图",
                   figsize=(16, 8)):
    """生成施工进度甘特图PNG"""
    tasks, project_start = parse_schedule(schedule_data)

    if not tasks:
        print("No tasks provided")
        return None

    fig, ax = plt.subplots(1, 1, figsize=figsize)

    # 配色方案 — 按任务类别
    colors = {
        "施工准备": "#3498db",
        "基础": "#e67e22",
        "杆塔": "#2ecc71",
        "架线": "#9b59b6",
        "电缆": "#1abc9c",
        "配电": "#e74c3c",
        "设备": "#f39c12",
        "调试": "#2980b9",
        "试验": "#8e44ad",
        "验收": "#27ae60",
        "其他": "#95a5a6",
    }

    def get_color(name: str) -> str:
        for key, color in colors.items():
            if key in name:
                return color
        return colors["其他"]

    y_positions = list(range(len(tasks)))

    for i, task in enumerate(tasks):
        task_start = project_start + timedelta(days=task.get("start_day", 0) - 1)
        duration = task.get("duration", 1)
        task_end = task_start + timedelta(days=duration)
        color = get_color(task.get("name", ""))

        ax.barh(i, duration, left=task_start, height=0.6,
                color=color, edgecolor='white', linewidth=0.5, alpha=0.9)

        # 在条形上标注任务名和天数
        ax.text(task_start + timedelta(days=duration / 2), i,
                f'{task.get("name","")} ({duration}天)',
                va='center', ha='center', fontsize=9, fontweight='bold',
                color='white' if duration > 5 else 'black')

    # Y轴标签
    ax.set_yticks(y_positions)
    ax.set_yticklabels([t.get("name", f"Task {i}") for i, t in enumerate(tasks)], fontsize=10)

    # X轴 — 日期格式
    ax.xaxis.set_major_locator(mdates.WeekdayLocator(interval=1))
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%m/%d'))
    plt.setp(ax.xaxis.get_majorticklabels(), rotation=45, ha='right', fontsize=8)

    ax.set_xlim(project_start, project_start + timedelta(days=max(
        t.get("start_day", 0) + t.get("duration", 1) for t in tasks) + 5))

    # 网格
    ax.grid(axis='x', alpha=0.3, linestyle='--')
    ax.set_axisbelow(True)

    # 图例
    legend_patches = [mpatches.Patch(color=c, label=k) for k, c in colors.items()]
    ax.legend(handles=legend_patches, loc='upper right', fontsize=8, ncol=3)

    # 标题
    ax.set_title(title, fontsize=14, fontweight='bold', pad=15)
    ax.set_xlabel("日期", fontsize=11)
    ax.set_ylabel("施工工序", fontsize=11)

    # 标注关键节点
    for i, task in enumerate(tasks):
        if task.get("milestone"):
            task_start = project_start + timedelta(days=task.get("start_day", 0) - 1)
            ax.annotate(task.get("milestone", "里程碑"),
                        xy=(task_start, i + 0.4), fontsize=7,
                        color='red', fontweight='bold',
                        arrowprops=dict(arrowstyle='->', color='red', lw=1))

    plt.tight_layout()
    fig.savefig(output_path, dpi=150, bbox_inches='tight', facecolor='white')
    plt.close(fig)
    print(f"Gantt chart saved to: {output_path}")
    return output_path


def generate_gantt_from_json(json_str: str, output_path: str = None) -> str:
    """从JSON字符串生成甘特图，供Agent调用"""
    data = json.loads(json_str)
    if output_path is None:
        output_path = os.path.join(os.path.dirname(__file__), "..", "output", "gantt_chart.png")
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    generate_gantt(data, output_path, data.get("title", "施工进度计划横道图"))
    return output_path


# ==============================
# CLI
# ==============================
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="生成施工进度甘特图")
    parser.add_argument("schedule", help="进度计划JSON字符串 或 JSON文件路径")
    parser.add_argument("-o", "--output", default="gantt_chart.png", help="输出PNG路径")
    parser.add_argument("-t", "--title", default="施工进度计划横道图", help="图表标题")
    args = parser.parse_args()

    # 尝试作为JSON字符串解析，否则当作文件路径
    try:
        data = json.loads(args.schedule)
    except json.JSONDecodeError:
        with open(args.schedule, 'r', encoding='utf-8') as f:
            data = json.load(f)

    generate_gantt(data, args.output, args.title)
