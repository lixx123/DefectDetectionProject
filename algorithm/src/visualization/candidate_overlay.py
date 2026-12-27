from math import ceil, floor

from PIL import ImageDraw, ImageFont


SIZE_COLORS = {'SMALL': '#38bdf8', 'MEDIUM': '#fbbf24', 'LARGE': '#fb7185'}


def draw_candidates(image, candidates, preview_scale=4):
    """Draw enlarged display boxes and label each with its RAW Feret length."""
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 17)
    width, height = image.size
    for number, (bbox, feret_px, grade) in enumerate(candidates, 1):
        color = SIZE_COLORS.get(grade, '#e2e8f0')
        x0, y0, x1, y1 = bbox
        dx = max((x1 - x0) / 4, (6 - (x1 - x0)) / 2)
        dy = max((y1 - y0) / 4, (6 - (y1 - y0)) / 2)
        left = max(0, floor((x0 - dx) / preview_scale))
        top = max(0, floor((y0 - dy) / preview_scale))
        right = min(width - 1, ceil((x1 + dx) / preview_scale) - 1)
        bottom = min(height - 1, ceil((y1 + dy) / preview_scale) - 1)
        draw.rectangle((left, top, right, bottom), outline=color, width=2)

        label = f'{number:03d}  {feret_px:.1f} px'
        tx0, ty0, tx1, ty1 = draw.textbbox((0, 0), label, font=font)
        label_width, label_height = tx1 - tx0 + 8, ty1 - ty0 + 6
        x = min(left, max(0, width - label_width))
        y = top - label_height - 2
        if y < 0:
            y = min(bottom + 2, max(0, height - label_height))
        draw.rectangle((x, y, x + label_width - 1, y + label_height - 1), fill='#161616')
        draw.text((x + 4 - tx0, y + 3 - ty0), label, fill=color, font=font)
