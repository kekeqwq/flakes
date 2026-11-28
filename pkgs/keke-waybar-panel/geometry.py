"""Surface-local popup layout; no GTK, global pointer API or host layout."""

MARGIN = 16
TOP = 12 + 40 + 14  # Waybar margin + height + floating gap, in logical pixels.


def placement(width, height, card_width, card_height, pointer_x, section):
    center = width / 2 if section == "clock" else pointer_x
    right = max(MARGIN, width - card_width - MARGIN)
    bottom = max(MARGIN, height - card_height - MARGIN)
    x = min(max(MARGIN, round(center - card_width / 2)), right)
    y = min(TOP, bottom)
    return int(x), int(y)


def monitor_index(outputs, connector, rectangles):
    """Match Niri's named output to one GDK logical monitor rectangle."""
    try:
        logical = outputs[connector]["logical"]
        target = tuple(logical[key] for key in ("x", "y", "width", "height"))
    except (KeyError, TypeError):
        return None
    matches = [index for index, rect in enumerate(rectangles) if rect == target]
    return matches[0] if len(matches) == 1 else None
