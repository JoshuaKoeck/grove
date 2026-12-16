"""grove's look: one palette for the Textual theme and for the text inside rows and cards."""

from textual.theme import Theme

BG = "#0D1017"
SURFACE = "#131722"
PANEL = "#1A1F2B"
BORDER = "#272D3B"
FG = "#D6DAE4"
MUTED = "#8189A0"
FAINT = "#4E566A"

PRIMARY = "#7AA2FF"  # soft blue: selection, primary actions
ACCENT = "#5EEAD4"  # teal: keys, links
VIOLET = "#B49CFF"  # shell tasks
RUNNING = "#F2B950"  # amber
SUCCESS = "#5BD69A"  # green
ERROR = "#FF6B7A"  # rose
STAR = "#F2C94C"  # pinned
BRAND = "#5BD69A"  # the logo's mint
BRAND_LIGHT = "#B6F2D3"  # a pixel of the logo just after it appears

# tinted backgrounds for pills
RUNNING_BG = "#2A2518"
SUCCESS_BG = "#14271E"
ERROR_BG = "#2D1A20"
PRIMARY_BG = "#1A2238"
NEUTRAL_BG = "#1E2330"

GROVE_THEME = Theme(
    name="grove",
    primary=PRIMARY,
    secondary=VIOLET,
    accent=ACCENT,
    foreground=FG,
    background=BG,
    surface=SURFACE,
    panel=PANEL,
    success=SUCCESS,
    warning=RUNNING,
    error=ERROR,
    dark=True,
    variables={
        "border": BORDER,
        "border-blurred": BORDER,
        "footer-background": SURFACE,
        "footer-key-foreground": ACCENT,
        "footer-description-foreground": MUTED,
        "input-selection-background": f"{PRIMARY} 35%",
        "scrollbar": PANEL,
        "scrollbar-hover": BORDER,
        "scrollbar-active": PRIMARY,
        "scrollbar-background": BG,
        "block-cursor-background": PRIMARY,
    },
)
