"""Declared players, colors, game modes, and sheet URLs."""

import re

CSV_URL = 'https://docs.google.com/spreadsheets/d/e/2PACX-1vTTikaqWVWPY9RNMASh76zdipiwF5XwwAq-TNgUDSVs6uU10BRvaATt8GidTikAvL6E1Jh6drNG04wd/pub?gid=0&single=true&output=csv'

# Game modes (v4+). Rules v2 (contract R3): every mode is shown on its own; HeadHunters is the
# mode shown by default and the mode of rows that carry none (versions before v4).
DEFAULT_GAME_MODE = 'HeadHunters'

# Labels of the known modes, in menu order. A mode missing here still shows, under a label
# derived from its id (game_mode_label).
GAME_MODES = {
    'HeadHunters': {'label': 'Head Hunters'},
    '13': {'label': 'Respawn 3'},
    'LastManStanding': {'label': 'Last Man Standing'},
    'TeamDeathmatch': {'label': 'Team Deathmatch'},
    'Warlord': {'label': 'Warlord'},
    'Power/Power': {'label': 'Power'},
    'Soccer/SOCCER': {'label': 'Soccer'},
    'Shift/Shift': {'label': 'Shift'},
    'Scroll/Scroll': {'label': 'Scroll'},
    'CaptureTheFlag/Capture the Flag': {'label': 'Capture the Flag'},
    'Custom': {'label': 'Custom'},
}

# Modes the mod may send (ingest contract §5.4, strict profile).
INGEST_MODES = (
    'HeadHunters',
    '13',
    'LastManStanding',
    'TeamDeathmatch',
    'Warlord',
    'Power/Power',
    'Soccer/SOCCER',
    'Custom',
    'Shift/Shift',
    'Scroll/Scroll',
    'CaptureTheFlag/Capture the Flag',
)

# Same characters as the historique profile accepts (contract §5.4).
_MODE_PATTERN = re.compile(r'^[A-Za-z0-9/ ]{1,40}$')


def normalize_game_mode(raw: str | None) -> str:
    """The row's own mode; HeadHunters only when the row carries no (usable) mode."""
    if isinstance(raw, str) and _MODE_PATTERN.match(raw):
        return raw
    return DEFAULT_GAME_MODE


def is_valid_game_mode(mode: str) -> bool:
    """True if mode is a well-formed game mode id."""
    return isinstance(mode, str) and bool(_MODE_PATTERN.match(mode))


def game_mode_label(mode: str) -> str:
    """Display label for a game mode id: known label, else derived from the id."""
    known = GAME_MODES.get(mode)
    if known:
        return known['label']
    name = (mode or '').split('/')[-1].strip() or DEFAULT_GAME_MODE
    return re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', name)


def available_game_modes(sessions) -> dict:
    """Modes for the filters menu: HeadHunters, then every mode present in sessions."""
    present = {s.get('mode', DEFAULT_GAME_MODE) for s in sessions} | {DEFAULT_GAME_MODE}
    ordered = [m for m in GAME_MODES if m in present]
    ordered += sorted(present - set(GAME_MODES), key=str.lower)
    return {m: {'label': game_mode_label(m)} for m in ordered}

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

