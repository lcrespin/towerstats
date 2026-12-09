"""Stats of one exact group in one mode, for the POST response (ingest contract §6, `group`).

Only the site's own calculations are used: the same filters as /?gameMode=…&groupId=…, the
season windows of the site, SessionStatsManager for wins, games and combat totals, and the dense
session ranks for the evening winners. Decisions of Louis (2026-12-09): evenings before season 1
count in all_time and history only; an evening with no win has no winner; kills/deaths only on
evenings with detailed stats (detailed_matches); history capped at 500; players in
alphabetical order.
"""

from datetime import date
from typing import Any, Dict, List, Optional

from .config import DEFAULT_GAME_MODE, game_mode_label
from .data_manager import SessionDataManager
from .elo import session_ranks_from_sorted
from .seasons import SEASONS, get_current_season_id
from .stats_manager import SessionStatsManager

HISTORY_LIMIT = 500


def group_sessions(sessions: List[Dict[str, Any]], group_id: str, mode: str) -> List[Dict[str, Any]]:
    """Sessions of exactly this group in this mode (same filters as the site)."""
    in_mode = SessionDataManager.filter_sessions_by_game_mode(sessions, mode)
    return SessionDataManager.filter_sessions_by_group_id(in_mode, group_id)


def evening_winners(session: Dict[str, Any]) -> List[str]:
    """Players ranked 1st (dense rank: a tie gives several winners); none when nobody won."""
    players = SessionDataManager.parse_session_data(session)
    if not players:
        return []
    ordered = sorted(players.items(), key=lambda item: (-item[1]['today'], item[0]))
    ranks = session_ranks_from_sorted(ordered)
    return sorted(p for p, stats in players.items() if ranks[p] == 1 and stats['today'] > 0)


def _date(session: Dict[str, Any]) -> str:
    return SessionDataManager.extract_date_str(str(session.get('date', '')))


def period_block(sessions: List[Dict[str, Any]], players: List[str],
                 date_start: Optional[str] = None, date_end: Optional[str] = None) -> Dict[str, Any]:
    """evenings, matches, detailed_matches and per-player totals for one window."""
    manager = SessionStatsManager(sessions, date_start=date_start, date_end=date_end)
    window = manager.sessions
    matches = 0
    for session in window:
        parsed = SessionDataManager.parse_session_data(session)
        matches += sum(stats['today'] for stats in parsed.values())
    wins = {row[0]: row[1] for row in manager.get_win_percentage_ranking()}
    combat = {row[0]: row for row in manager.get_kill_death_stats()}
    detailed = manager._get_player_games_played(detailed_only=True)
    evenings_won = {player: 0 for player in players}
    for session in window:
        for player in evening_winners(session):
            evenings_won[player] = evenings_won.get(player, 0) + 1
    dates = sorted(d for d in (_date(s) for s in window) if d)
    return {
        'first_evening': dates[0] if dates else None,
        'last_evening': dates[-1] if dates else None,
        'evenings': len(window),
        'matches': matches,
        'detailed_matches': max(detailed.values(), default=0),
        'players': {
            player: {
                'wins': wins.get(player, 0),
                'evenings_won': evenings_won.get(player, 0),
                'kills': combat[player][1] if player in combat else 0,
                'deaths': combat[player][2] if player in combat else 0,
                'self_kills': combat[player][3] if player in combat else 0,
            }
            for player in players
        },
    }


def build_group_stats(sessions: List[Dict[str, Any]], evening: Dict[str, Any],
                      today: Optional[date] = None) -> Dict[str, Any]:
    """The `group` block for the evening's exact group and mode."""
    group_id = evening['id']
    mode = evening.get('mode', DEFAULT_GAME_MODE)
    mine = group_sessions(sessions, group_id, mode)
    players = sorted({
        player for session in mine for player in SessionDataManager.parse_session_data(session)
    } | set(group_id.split('-')))
    current = get_current_season_id(today or date.fromisoformat(_date(evening)))

    seasons = []
    for season in sorted(SEASONS, key=lambda s: s['start'], reverse=True):
        block = period_block(mine, players, season['start'], season['end'])
        if block['evenings'] == 0 and season['id'] != current:
            continue
        seasons.append({
            'id': season['id'], 'label': season['label'],
            'start': season['start'], 'end': season['end'],
            **block,
        })

    ordered = sorted(mine, key=_date, reverse=True)
    history = []
    for session in ordered[:HISTORY_LIMIT]:
        parsed = SessionDataManager.parse_session_data(session)
        history.append({
            'date': _date(session),
            'matches': sum(stats['today'] for stats in parsed.values()),
            'wins': {player: parsed[player]['today'] for player in sorted(parsed)},
            'winners': evening_winners(session),
        })

    return {
        'id': group_id,
        'mode': mode,
        'mode_label': game_mode_label(mode),
        'players': players,
        'current_season': current,
        'seasons': seasons,
        'all_time': period_block(mine, players),
        'history': history,
        'history_truncated': len(ordered) > HISTORY_LIMIT,
    }
