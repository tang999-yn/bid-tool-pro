"""
标书导出为 Word (.docx)
"""
from docx import Document
from docx.shared import Inches, Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.style import WD_STYLE_TYPE
import re
import os


def markdown_to_docx(md_text: str, output_path: str, title: str = "标书拆解Pro 输出"):
    """将Markdown格式的标书内容转换为Word文档"""
    doc = Document()

    # 设置默认字体
    style = doc.styles['Normal']
    font = style.font
    font.name = '宋体'
    font.size = Pt(11)
    style.paragraph_format.line_spacing = 1.5
    style.paragraph_format.space_after = Pt(4)

    # 设置页边距
    for section in doc.sections:
        section.top_margin = Cm(2.5)
        section.bottom_margin = Cm(2.5)
        section.left_margin = Cm(3)
        section.right_margin = Cm(2.5)

    lines = md_text.split('\n')
    i = 0
    while i < len(lines):
        line = lines[i].strip()

        # 空行跳过
        if not line:
            i += 1
            continue

        # 标题 # ## ###
        if line.startswith('# '):
            p = doc.add_heading(line[2:], level=1)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif line.startswith('## '):
            doc.add_heading(line[3:], level=2)
        elif line.startswith('### '):
            doc.add_heading(line[4:], level=3)
        elif line.startswith('#### '):
            doc.add_heading(line[5:], level=4)

        # 图片
        elif line.startswith('!['):
            # ![description](path)
            m = re.match(r'!\[.*?\]\((.+?)\)', line)
            if m:
                img_path = m.group(1)
                # 尝试相对于output目录
                output_dir = os.path.dirname(output_path)
                full_img_path = os.path.join(output_dir, img_path)
                if os.path.exists(full_img_path):
                    doc.add_picture(full_img_path, width=Inches(6))
                    last_paragraph = doc.paragraphs[-1]
                    last_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER

        # 代码块 ``` ... ```
        elif line.startswith('```'):
            code_lines = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith('```'):
                code_lines.append(lines[i])
                i += 1
            if code_lines:
                p = doc.add_paragraph()
                p.style = doc.styles['Normal']
                run = p.add_run('\n'.join(code_lines))
                run.font.name = 'Consolas'
                run.font.size = Pt(8)
                run.font.color.rgb = RGBColor(0x33, 0x33, 0x33)

        # 分隔线
        elif line.startswith('---') or line.startswith('==='):
            doc.add_paragraph('_' * 60)

        # 表格检测: | col1 | col2 |
        elif '|' in line and line.count('|') >= 2:
            rows = []
            while i < len(lines) and '|' in lines[i]:
                row_text = lines[i].strip()
                if not row_text.startswith('|---') and not row_text.startswith('|--'):
                    cells = [c.strip() for c in row_text.split('|')[1:-1]]
                    rows.append(cells)
                i += 1
            i -= 1  # 回退一行

            if rows:
                num_cols = max(len(r) for r in rows)
                table = doc.add_table(rows=len(rows), cols=num_cols, style='Table Grid')
                for r_idx, row_data in enumerate(rows):
                    for c_idx, cell_text in enumerate(row_data):
                        if c_idx < num_cols:
                            cell = table.cell(r_idx, c_idx)
                            cell.text = cell_text
                            # 表头加粗
                            if r_idx == 0:
                                for paragraph in cell.paragraphs:
                                    for run in paragraph.runs:
                                        run.bold = True

        # 普通段落
        else:
            # 检测加粗 **text**
            p = doc.add_paragraph()
            parts = re.split(r'(\*\*.*?\*\*)', line)
            for part in parts:
                if part.startswith('**') and part.endswith('**'):
                    run = p.add_run(part[2:-2])
                    run.bold = True
                elif part.startswith('【') and '】' in part:
                    # 标红内容【需补充】【需填写】等
                    run = p.add_run(part)
                    run.font.color.rgb = RGBColor(0xCC, 0x00, 0x00)
                    run.bold = True
                else:
                    p.add_run(part)

        i += 1

    # 保存
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    doc.save(output_path)
    print(f"Word saved: {output_path}")
    return output_path
