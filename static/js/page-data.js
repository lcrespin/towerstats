// Page data rendered by the server as JSON (no inline script, so the CSP can forbid them).
// Top-level constants are shared with app.js, which is loaded right after.
const pageData = JSON.parse(document.getElementById('page-data').textContent);
const rankingsByGroup = pageData.rankingsByGroup;
const playerColors = pageData.playerColors;
const playerPortraits = pageData.playerPortraits;
const isCareerView = pageData.isCareerView;
const allSessions = pageData.allSessions;
const liveSession = pageData.liveSession;
const liveActive = pageData.liveActive;
const hasDetailedStats = pageData.hasDetailedStats;
const eveningCurveData = pageData.eveningCurveData;
const eloEvolutionData = pageData.eloEvolutionData;
const eloMatchEvolutionData = pageData.eloMatchEvolutionData;
const winRateEvolutionData = pageData.winRateEvolutionData;
const killRelationshipsData = pageData.killRelationshipsData;
const killRelationshipsTotalsData = pageData.killRelationshipsTotalsData;
const allPlayersForMatrix = pageData.allPlayersForMatrix;
const maxKillsInMatrix = pageData.maxKillsInMatrix;
let currentPage = 1;
const sessionsPerPage = 10;
let filteredSessions = allSessions.slice();
let totalPages = Math.ceil(filteredSessions.length / sessionsPerPage);
