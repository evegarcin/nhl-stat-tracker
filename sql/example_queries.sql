-- Example explorations once data/nhl.db is built.
-- Run with: sqlite3 -header -column data/nhl.db < sql/example_queries.sql
--
-- Reminder: data source is MoneyPuck.com (non-commercial use, with credit).
-- Season = starting year: 2025 means 2025-26; 2026 means 2026-27 (in progress).

-- 1. What seasons are loaded, and which are complete?
SELECT season, season_label, status, is_complete
FROM seasons
ORDER BY season;

-- 2. Scoring leaders in the last completed season (minimum 40 GP).
SELECT
    player_name, team, position, age_at_season_start AS age,
    games_played AS gp, goals, assists, points,
    points_per_game AS ppg, power_play_points AS ppp,
    on_ice_x_goals_pct AS on_ice_xg_pct
FROM skater_season_totals
WHERE season = 2025 AND games_played >= 40
ORDER BY points DESC
LIMIT 15;

-- 3. A player's career arc: change the name to any player in `players`.
SELECT
    season_label, team, age_at_season_start AS age, games_played AS gp,
    goals, assists, points, points_per_game AS ppg, points_per_60,
    power_play_points AS ppp, on_ice_x_goals_pct AS on_ice_xg_pct
FROM skater_season_totals
WHERE player_name = 'Connor McDavid'
ORDER BY season;

-- 4. Biggest year-over-year point jumps from 2024-25 to 2025-26
--    (players with at least 60 GP in both seasons).
WITH qualified AS (
    SELECT season, season_label, player_id, player_name, team, points, points_per_game
    FROM skater_season_totals
    WHERE season IN (2024, 2025) AND games_played >= 60
)
SELECT
    cur.season_label, cur.player_name, cur.team,
    prev.points AS previous_points, cur.points,
    cur.points - prev.points AS point_change,
    ROUND(cur.points_per_game - prev.points_per_game, 3) AS ppg_change
FROM qualified AS cur
JOIN qualified AS prev
  ON prev.player_id = cur.player_id
 AND prev.season = cur.season - 1
WHERE cur.season = 2025
ORDER BY point_change DESC
LIMIT 15;

-- 5. Young forwards: age <= 23 in 2025-26, minimum 40 GP.
SELECT
    player_name, team, position, age_at_season_start AS age, games_played AS gp,
    goals, assists, points, points_per_game AS ppg, power_play_points AS ppp
FROM skater_season_totals
WHERE season = 2025
  AND age_at_season_start <= 23
  AND games_played >= 40
ORDER BY points DESC
LIMIT 15;

-- 6. Teammate context: Connor McDavid's most-used 5-on-5 forward linemates
--    in 2025-26. Shared minutes are summed across distinct forward-line rows.
SELECT
    a.season_label,
    b.player_name AS teammate,
    COUNT(*) AS line_combinations,
    ROUND(SUM(a.line_ice_time) / 60.0, 1) AS shared_5v5_minutes
FROM skater_linemates AS a
JOIN skater_linemates AS b
  ON b.season = a.season
 AND b.team = a.team
 AND b.line_id = a.line_id
 AND b.player_id <> a.player_id
WHERE a.line_type = 'line'
  AND a.player_name = 'Connor McDavid'
  AND a.season = 2025
GROUP BY a.season_label, b.player_name
ORDER BY shared_5v5_minutes DESC
LIMIT 10;

-- 7. Most-used forward lines in 2025-26, with their on-ice results.
SELECT
    team, line_name, players,
    games_played, ROUND(ice_time / 60.0, 1) AS minutes_5v5,
    x_goals_pct, corsi_pct, goals_for, goals_against
FROM line_combos
WHERE season = 2025 AND line_type = 'forward_line'
ORDER BY ice_time DESC
LIMIT 15;

-- 8. A simple exposure-weighted teammate scoring context (exploratory, not causal):
--    5-on-5 hours shared with each teammate, weighted by that teammate's total points.
WITH forward_lines AS (
    SELECT
        a.season, a.player_id, a.player_name, a.line_ice_time,
        t.points AS teammate_points
    FROM skater_linemates AS a
    JOIN skater_linemates AS b
      ON b.season = a.season
     AND b.team = a.team
     AND b.line_id = a.line_id
     AND b.player_id <> a.player_id
    JOIN skater_season_totals AS t
      ON t.season = a.season
     AND t.player_id = b.player_id
    WHERE a.line_type = 'line'
      AND a.season = 2025
)
SELECT
    player_name,
    ROUND(SUM(line_ice_time) / 3600.0, 1) AS tracked_5v5_hours,
    ROUND(
        SUM(line_ice_time * teammate_points) / SUM(line_ice_time), 1
    ) AS ice_time_weighted_teammate_points
FROM forward_lines
GROUP BY player_id, player_name
HAVING SUM(line_ice_time) >= 36000  -- at least 10 tracked 5v5 hours
ORDER BY ice_time_weighted_teammate_points DESC
LIMIT 15;

-- 9. Team dashboard for 2025-26.
SELECT
    team, games_played AS gp,
    x_goals_pct, corsi_pct, fenwick_pct,
    goals_for AS gf, goals_against AS ga, goal_diff,
    power_play_goals_for AS ppg, penalty_kill_goals_against AS pkga,
    faceoff_win_pct
FROM team_season_totals
WHERE season = 2025
ORDER BY x_goals_pct DESC;

-- 10. Goalies with at least 20 GP in 2025-26, ranked by goals saved above expected.
--     (Wins and shutouts are not in MoneyPuck's season summary.)
SELECT
    player_name, team, age_at_season_start AS age, games_played AS gp,
    save_pct, goals_against_avg AS gaa,
    goals_saved_above_expected AS gsae
FROM goalie_season_totals
WHERE season = 2025 AND games_played >= 20
ORDER BY goals_saved_above_expected DESC
LIMIT 15;

-- 11. Career arc with draft pedigree, role, and 5-on-5 teammate context.
SELECT
    season_label, team, age_at_season_start AS age, games_played AS gp,
    draft_label, draft_tier, is_rookie_season,
    points, points_per_game AS ppg, points_per_60,
    ROUND(power_play_ice_time_per_game / 60.0, 2) AS pp_min_per_game,
    teammate_ppg_weighted, top_teammate_name,
    ROUND(teammate_coverage_pct, 2) AS teammate_coverage
FROM player_season_analysis
WHERE player_name = 'Connor McDavid'
ORDER BY season;

-- 12. Breakout seasons in the latest complete season: young skaters with a
--     meaningful prior-season baseline, ranked by points-per-game jump.
SELECT
    player_name, team, age_at_season_start AS age, draft_label,
    games_played AS gp, prev_points, points, prev_points_per_game, points_per_game,
    points_per_game_change AS delta_ppg,
    ROUND(power_play_ice_time_per_game_change / 60.0, 2) AS delta_pp_min,
    teammate_ppg_change AS delta_teammate_ppg,
    shooting_pct_change AS delta_shooting_pct,
    on_ice_x_goals_pct_change AS delta_on_ice_xg_pct,
    ROUND(teammate_coverage_pct, 2) AS teammate_coverage
FROM player_season_analysis
WHERE season = 2025
  AND games_played >= 50
  AND prev_games_played >= 40
  AND age_at_season_start <= 25
ORDER BY points_per_game_change DESC
LIMIT 20;

-- 13. Best rookie scoring seasons since 2008-09 (complete seasons, 40+ GP).
SELECT
    player_name, season_label, team, age_at_season_start AS age, draft_label,
    games_played AS gp, points, points_per_game AS ppg,
    power_play_points AS pp_points,
    ROUND(power_play_ice_time_per_game / 60.0, 2) AS pp_min_per_game,
    teammate_ppg_weighted,
    ROUND(teammate_coverage_pct, 2) AS teammate_coverage
FROM rookie_seasons
WHERE is_season_complete = 1 AND games_played >= 40
ORDER BY points_per_game DESC, points DESC
LIMIT 20;

-- 14. Rookie seasons by draft tier (complete seasons, 40+ GP).
SELECT
    draft_tier,
    COUNT(*) AS rookie_seasons,
    ROUND(AVG(games_played), 1) AS avg_gp,
    ROUND(AVG(age_at_season_start), 1) AS avg_age,
    ROUND(AVG(points_per_game), 3) AS avg_ppg,
    ROUND(AVG(power_play_ice_time_per_game) / 60.0, 2) AS avg_pp_min,
    ROUND(AVG(teammate_ppg_weighted), 3) AS avg_teammate_ppg
FROM rookie_seasons
WHERE is_season_complete = 1 AND games_played >= 40
GROUP BY draft_tier
ORDER BY CASE draft_tier
    WHEN 'Top 3' THEN 1 WHEN 'Top 10' THEN 2 WHEN 'Rest of 1st' THEN 3
    WHEN '2nd-3rd' THEN 4 WHEN '4th-7th' THEN 5 WHEN '8th+' THEN 6 ELSE 7 END;

-- 15. Highest ice-time-weighted teammate scoring context in 2025-26
--     (min 50 GP and at least 60% tracked 5-on-5 coverage).
SELECT
    player_name, team, position, draft_label, games_played AS gp,
    points_per_game AS ppg, teammate_ppg_weighted, top_teammate_name,
    ROUND(teammate_coverage_pct, 2) AS teammate_coverage
FROM player_season_analysis
WHERE season = 2025
  AND games_played >= 50
  AND teammate_coverage_pct >= 0.60
ORDER BY teammate_ppg_weighted DESC
LIMIT 15;
