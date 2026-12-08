"""Declared players, colors, game modes, and sheet URLs."""

CSV_URL = 'https://docs.google.com/spreadsheets/d/e/2PACX-1vTTikaqWVWPY9RNMASh76zdipiwF5XwwAq-TNgUDSVs6uU10BRvaATt8GidTikAvL6E1Jh6drNG04wd/pub?gid=0&single=true&output=csv'

# Game modes (v4+); missing mode in source data defaults to HeadHunters
DEFAULT_GAME_MODE = 'HeadHunters'

GAME_MODES = {
    'HeadHunters': {'label': 'Head Hunters'},
    '13': {'label': 'Respawn 3'},
}


# Modes the mod may send (ingest contract §5.4, strict profile). Display still uses GAME_MODES.
INGEST_MODES = (
    'HeadHunters',
    '13',
    'LastManStanding',
    'Power/Power',
    'Soccer/SOCCER',
    'Custom',
    'Shift/Shift',
    'Scroll/Scroll',
    'CaptureTheFlag/Capture the Flag',
)


def normalize_game_mode(raw: str | None) -> str:
    """Return a known game mode id; default to HeadHunters for missing/unknown values."""
    if raw and raw in GAME_MODES:
        return raw
    return DEFAULT_GAME_MODE


def is_valid_game_mode(mode: str) -> bool:
    """True if mode is a configured game mode id."""
    return mode in GAME_MODES


def game_mode_label(mode: str) -> str:
    """Display label for a game mode id."""
    return GAME_MODES.get(mode, GAME_MODES[DEFAULT_GAME_MODE])['label']

# Win/lose messages sheet (columns: NOMwin, NOMlose per player)
MESSAGES_CSV_URL = 'https://docs.google.com/spreadsheets/d/e/2PACX-1vTyNKz-IP1qJHMNpW8SFpvYOy_IXA9uDbN8FxZEOZRAR1kbP1ABb35ZKnhvB-0MJ_-d96ddIqER38fR/pub?gid=0&single=true&output=csv'

# Allowlist of declared players (and their display colors). Unknown names are dropped.
PLAYER_TO_COLOR = {
    'MEHDI': '#FFC0CB',
    'JULIEN': '#90EE90',
    'LOUIS': '#FFA500',
    'ALEX': '#FFFF00',
    'ERIC': '#9370DB',
    'BENOIT': '#4169E1',
    'DAVID': '#FFFFFF',
    'ZAYA': '#FF3333',
}

PLAYER_TO_PORTRAIT = {
    'BENOIT': '/static/images/altCyan-portrait-selected.png',
    'MEHDI': '/static/images/pink-portrait-selected.png',
    'LOUIS': '/static/images/altOrange-portrait-selected.png',
    'ERIC': '/static/images/purple-portrait-selected.png',
    'DAVID': '/static/images/white-portrait-selected.png',
    'JULIEN': '/static/images/green-portrait-selected.png',
}

# Sheet names that should display as a declared player.
PLAYER_NAME_ALIASES = {
    'ALEXANDRE': 'ALEX',
}


def canonical_player_name(player_name) -> str | None:
    """Return the declared player id, or None when the name is not in PLAYER_TO_COLOR."""
    if not isinstance(player_name, str):
        return None
    normalized = player_name.strip().upper()
    if not normalized:
        return None
    normalized = PLAYER_NAME_ALIASES.get(normalized, normalized)
    if normalized in PLAYER_TO_COLOR:
        return normalized
    return None


def get_player_color(player_name):
    """Display color for a declared player; gold for anyone else."""
    canonical = canonical_player_name(player_name)
    if canonical:
        return PLAYER_TO_COLOR[canonical]
    return '#FFD700'


def get_player_portrait(player_name):
    """Portrait image URL for a player, or None when none is available."""
    canonical = canonical_player_name(player_name)
    return PLAYER_TO_PORTRAIT.get(canonical) if canonical else None

