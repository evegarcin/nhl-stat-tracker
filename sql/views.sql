-- Human-friendly, analysis-ready views over the cleaned MoneyPuck tables.
-- All rates are computed from the source totals; nothing is imputed.
--
-- Conventions:
--   * "all" situation = every game state combined (the season total row).
--   * ice_time is in seconds, so per-60 rates multiply by 3600.
--   * season 2026 = 2026-27; check is_season_complete / season_status.

DROP VIEW IF EXISTS rookie_seasons;
DROP VIEW IF EXISTS player_draft;
DROP VIEW IF EXISTS forward_line_pairs;
DROP VIEW IF EXISTS skater_linemates;
DROP VIEW IF EXISTS line_combos;
DROP VIEW IF EXISTS line_member_names;
DROP VIEW IF EXISTS team_season_totals;
DROP VIEW IF EXISTS goalie_season_totals;
DROP VIEW IF EXISTS skater_season_totals;

-- One row per skater-season (situation = 'all'), with rates, power-play usage,
-- and on-ice context that can proxy linemate / deployment effects.
CREATE VIEW skater_season_totals AS
SELECT
    s.season,
    s.season_label,
    se.status AS season_status,
    se.is_complete AS is_season_complete,
    s.player_id,
    s.player_name,
    s.team,
    s.position,
    CASE
        WHEN p.birth_date IS NULL THEN NULL
        ELSE CAST(strftime('%Y', printf('%04d-10-01', s.season)) AS INTEGER)
             - CAST(strftime('%Y', p.birth_date) AS INTEGER)
             - (strftime('%m-%d', printf('%04d-10-01', s.season))
                < strftime('%m-%d', p.birth_date))
    END AS age_at_season_start,
    CAST(s.games_played AS INTEGER) AS games_played,
    CAST(s.i_f_goals AS INTEGER) AS goals,
    CAST(s.i_f_primary_assists AS INTEGER) AS primary_assists,
    CAST(s.i_f_secondary_assists AS INTEGER) AS secondary_assists,
    CAST(s.i_f_primary_assists + s.i_f_secondary_assists AS INTEGER) AS assists,
    CAST(s.i_f_points AS INTEGER) AS points,
    ROUND(1.0 * s.i_f_points / NULLIF(s.games_played, 0), 3) AS points_per_game,
    ROUND(1.0 * s.i_f_goals / NULLIF(s.games_played, 0), 3) AS goals_per_game,
    ROUND(1.0 * (s.i_f_primary_assists + s.i_f_secondary_assists)
          / NULLIF(s.games_played, 0), 3) AS assists_per_game,
    CAST(s.i_f_shots_on_goal AS INTEGER) AS shots_on_goal,
    ROUND(1.0 * s.i_f_goals / NULLIF(s.i_f_shots_on_goal, 0), 4) AS shooting_pct,
    ROUND(s.i_f_x_goals, 2) AS x_goals,
    ROUND(s.i_f_goals - s.i_f_x_goals, 2) AS goals_above_expected,
    ROUND(s.i_f_points * 3600.0 / NULLIF(s.ice_time, 0), 3) AS points_per_60,
    ROUND(s.i_f_goals * 3600.0 / NULLIF(s.ice_time, 0), 3) AS goals_per_60,
    ROUND(s.i_f_x_goals * 3600.0 / NULLIF(s.ice_time, 0), 3) AS x_goals_per_60,
    s.ice_time AS ice_time_seconds,
    ROUND(1.0 * s.ice_time / NULLIF(s.games_played, 0), 1) AS ice_time_per_game,
    pp.ice_time AS power_play_ice_time_seconds,
    ROUND(1.0 * pp.ice_time / NULLIF(s.games_played, 0), 1) AS power_play_ice_time_per_game,
    CAST(pp.i_f_points AS INTEGER) AS power_play_points,
    CAST(pp.i_f_goals AS INTEGER) AS power_play_goals,
    CAST(pp.i_f_primary_assists + pp.i_f_secondary_assists AS INTEGER) AS power_play_assists,
    ROUND(s.game_score, 2) AS game_score,
    ROUND(1.0 * s.game_score / NULLIF(s.games_played, 0), 3) AS game_score_per_game,
    CAST(s.on_ice_f_goals AS INTEGER) AS on_ice_goals_for,
    CAST(s.on_ice_a_goals AS INTEGER) AS on_ice_goals_against,
    ROUND(s.on_ice_f_x_goals, 2) AS on_ice_x_goals_for,
    ROUND(s.on_ice_a_x_goals, 2) AS on_ice_x_goals_against,
    s.on_ice_x_goals_percentage AS on_ice_x_goals_pct,
    s.on_ice_corsi_percentage AS on_ice_corsi_pct,
    s.on_ice_fenwick_percentage AS on_ice_fenwick_pct,
    ROUND(s.on_ice_f_goals * 3600.0 / NULLIF(s.ice_time, 0), 3) AS on_ice_goals_for_per_60,
    ROUND(s.on_ice_a_goals * 3600.0 / NULLIF(s.ice_time, 0), 3) AS on_ice_goals_against_per_60,
    ROUND(s.on_ice_f_x_goals * 3600.0 / NULLIF(s.ice_time, 0), 3) AS on_ice_x_goals_for_per_60,
    ROUND(s.on_ice_a_x_goals * 3600.0 / NULLIF(s.ice_time, 0), 3) AS on_ice_x_goals_against_per_60,
    ROUND(1.0 * s.on_ice_f_goals / NULLIF(s.on_ice_f_shots_on_goal, 0), 4) AS on_ice_shooting_pct
FROM skater_seasons AS s
JOIN seasons AS se ON se.season = s.season
LEFT JOIN players AS p ON p.player_id = s.player_id
LEFT JOIN skater_seasons AS pp
       ON pp.season = s.season
      AND pp.player_id = s.player_id
      AND pp.situation = '5on4'
WHERE s.situation = 'all';

-- One row per goalie-season (situation = 'all'). Wins and shutouts are not in
-- MoneyPuck's season summary; those need game-level data.
CREATE VIEW goalie_season_totals AS
SELECT
    g.season,
    g.season_label,
    se.status AS season_status,
    se.is_complete AS is_season_complete,
    g.player_id,
    g.player_name,
    g.team,
    g.position,
    CASE
        WHEN p.birth_date IS NULL THEN NULL
        ELSE CAST(strftime('%Y', printf('%04d-10-01', g.season)) AS INTEGER)
             - CAST(strftime('%Y', p.birth_date) AS INTEGER)
             - (strftime('%m-%d', printf('%04d-10-01', g.season))
                < strftime('%m-%d', p.birth_date))
    END AS age_at_season_start,
    CAST(g.games_played AS INTEGER) AS games_played,
    g.ice_time AS ice_time_seconds,
    ROUND(1.0 * g.ice_time / NULLIF(g.games_played, 0), 1) AS ice_time_per_game,
    CAST(g.goals AS INTEGER) AS goals_against,
    CAST(g.on_goal AS INTEGER) AS shots_on_goal_against,
    CAST(g.on_goal - g.goals AS INTEGER) AS saves,
    ROUND(1.0 - 1.0 * g.goals / NULLIF(g.on_goal, 0), 4) AS save_pct,
    ROUND(g.goals * 3600.0 / NULLIF(g.ice_time, 0), 3) AS goals_against_avg,
    ROUND(g.x_goals, 2) AS x_goals_against,
    ROUND(g.x_goals - g.goals, 2) AS goals_saved_above_expected,
    ROUND(g.x_goals * 3600.0 / NULLIF(g.ice_time, 0), 3) AS x_goals_against_per_60,
    CAST(g.unblocked_shot_attempts AS INTEGER) AS unblocked_shot_attempts
FROM goalie_seasons AS g
JOIN seasons AS se ON se.season = g.season
LEFT JOIN players AS p ON p.player_id = g.player_id
WHERE g.situation = 'all';

-- One row per team-season (situation = 'all') plus special-teams context.
CREATE VIEW team_season_totals AS
WITH pp AS (
    SELECT season, team,
           goals_for AS power_play_goals_for,
           x_goals_for AS power_play_x_goals_for
    FROM team_seasons
    WHERE situation = '5on4'
),
pk AS (
    SELECT season, team,
           goals_against AS penalty_kill_goals_against,
           x_goals_against AS penalty_kill_x_goals_against
    FROM team_seasons
    WHERE situation = '4on5'
)
SELECT
    t.season,
    t.season_label,
    se.status AS season_status,
    se.is_complete AS is_season_complete,
    t.team,
    CAST(t.games_played AS INTEGER) AS games_played,
    ROUND(t.x_goals_for, 2) AS x_goals_for,
    ROUND(t.x_goals_against, 2) AS x_goals_against,
    t.x_goals_percentage AS x_goals_pct,
    t.corsi_percentage AS corsi_pct,
    t.fenwick_percentage AS fenwick_pct,
    CAST(t.goals_for AS INTEGER) AS goals_for,
    CAST(t.goals_against AS INTEGER) AS goals_against,
    CAST(t.goals_for - t.goals_against AS INTEGER) AS goal_diff,
    ROUND(1.0 * t.goals_for / NULLIF(t.games_played, 0), 3) AS goals_for_per_game,
    ROUND(1.0 * t.goals_against / NULLIF(t.games_played, 0), 3) AS goals_against_per_game,
    ROUND(1.0 * t.x_goals_for / NULLIF(t.games_played, 0), 3) AS x_goals_for_per_game,
    ROUND(1.0 * t.x_goals_against / NULLIF(t.games_played, 0), 3) AS x_goals_against_per_game,
    CAST(t.shots_on_goal_for AS INTEGER) AS shots_on_goal_for,
    CAST(t.shots_on_goal_against AS INTEGER) AS shots_on_goal_against,
    CAST(t.shot_attempts_for AS INTEGER) AS shot_attempts_for,
    CAST(t.shot_attempts_against AS INTEGER) AS shot_attempts_against,
    CAST(t.unblocked_shot_attempts_for AS INTEGER) AS unblocked_shot_attempts_for,
    CAST(t.unblocked_shot_attempts_against AS INTEGER) AS unblocked_shot_attempts_against,
    ROUND(1.0 * t.goals_for / NULLIF(t.shots_on_goal_for, 0), 4) AS shooting_pct,
    CAST(pp.power_play_goals_for AS INTEGER) AS power_play_goals_for,
    ROUND(pp.power_play_x_goals_for, 2) AS power_play_x_goals_for,
    CAST(pk.penalty_kill_goals_against AS INTEGER) AS penalty_kill_goals_against,
    ROUND(pk.penalty_kill_x_goals_against, 2) AS penalty_kill_x_goals_against,
    ROUND(1.0 * t.face_offs_won_for / NULLIF(t.face_offs_won_for + t.face_offs_won_against, 0), 4) AS faceoff_win_pct,
    CAST(t.penalties_for AS INTEGER) AS penalties_for,
    CAST(t.penalty_minutes_for AS INTEGER) AS penalty_minutes_for,
    CAST(t.penalties_against AS INTEGER) AS penalties_against,
    CAST(t.penalty_minutes_against AS INTEGER) AS penalty_minutes_against,
    CAST(t.hits_for AS INTEGER) AS hits_for,
    CAST(t.takeaways_for AS INTEGER) AS takeaways_for,
    CAST(t.giveaways_for AS INTEGER) AS giveaways_for
FROM team_seasons AS t
JOIN seasons AS se ON se.season = t.season
LEFT JOIN pp ON pp.season = t.season AND pp.team = t.team
LEFT JOIN pk ON pk.season = t.season AND pk.team = t.team
WHERE t.situation = 'all';

-- Decoded line members with names. Use this (not lineName) to identify players.
CREATE VIEW line_member_names AS
SELECT
    lm.season,
    se.season_label,
    lm.team,
    lm.line_id,
    lm.ordinal,
    lm.player_id,
    COALESCE(p.player_name, 'Unknown') AS player_name
FROM line_members AS lm
JOIN seasons AS se ON se.season = lm.season
LEFT JOIN players AS p ON p.player_id = lm.player_id;

-- One row per 5-on-5 forward line or defence pairing, with member names.
CREATE VIEW line_combos AS
WITH member_list AS (
    SELECT
        season,
        team,
        line_id,
        COUNT(*) AS player_count,
        GROUP_CONCAT(player_name, ' | ') AS players
    FROM line_member_names
    GROUP BY season, team, line_id
)
SELECT
    ls.season,
    se.season_label,
    ls.team,
    ls.line_id,
    ls.line_name,
    ls.position AS line_type,
    CASE ls.position
        WHEN 'line' THEN 'forward_line'
        WHEN 'pairing' THEN 'defense_pairing'
        ELSE ls.position
    END AS line_unit,
    ls.games_played,
    ls.ice_time,
    ls.x_goals_percentage AS x_goals_pct,
    ls.corsi_percentage AS corsi_pct,
    ls.fenwick_percentage AS fenwick_pct,
    ls.x_goals_for,
    ls.x_goals_against,
    ls.goals_for,
    ls.goals_against,
    ml.player_count,
    ml.players
FROM line_seasons AS ls
JOIN seasons AS se ON se.season = ls.season
LEFT JOIN member_list AS ml
       ON ml.season = ls.season
      AND ml.team = ls.team
      AND ml.line_id = ls.line_id;

-- One row per player per 5-on-5 line/pairing. Filter line_type = 'line' for
-- forwards, or self-join on (season, team, line_id) to list teammates.
CREATE VIEW skater_linemates AS
SELECT
    ls.season,
    se.season_label,
    ls.team,
    ls.line_id,
    ls.line_name,
    ls.position AS line_type,
    ls.games_played AS line_games_played,
    ls.ice_time AS line_ice_time,
    ls.x_goals_percentage AS x_goals_pct,
    ls.corsi_percentage AS corsi_pct,
    ls.fenwick_percentage AS fenwick_pct,
    ls.x_goals_for,
    ls.x_goals_against,
    ls.goals_for,
    ls.goals_against,
    lm.ordinal,
    lm.player_id,
    p.player_name
FROM line_seasons AS ls
JOIN seasons AS se ON se.season = ls.season
JOIN line_members AS lm
  ON lm.season = ls.season
 AND lm.team = ls.team
 AND lm.line_id = ls.line_id
LEFT JOIN players AS p ON p.player_id = lm.player_id;

-- Unordered forward-line teammate pairs. Each three-man line produces 3 rows.
CREATE VIEW forward_line_pairs AS
SELECT
    a.season,
    a.season_label,
    a.team,
    a.line_id,
    a.line_name,
    a.line_ice_time,
    a.line_games_played,
    a.x_goals_for,
    a.x_goals_against,
    a.x_goals_pct,
    a.corsi_pct,
    a.player_id AS player_1_id,
    a.player_name AS player_1,
    b.player_id AS player_2_id,
    b.player_name AS player_2
FROM skater_linemates AS a
JOIN skater_linemates AS b
  ON b.season = a.season
 AND b.team = a.team
 AND b.line_id = a.line_id
 AND b.ordinal > a.ordinal
WHERE a.line_type = 'line';

-- Draft-pick mapping as a compact player dimension. Every matched player has
-- at most one row here; players absent from this view are treated as undrafted.
CREATE VIEW player_draft AS
SELECT
    player_id,
    draft_year,
    round AS draft_round,
    overall_pick AS draft_overall_pick,
    team_abbrev AS draft_team_abbrev,
    team_name AS draft_team_name,
    position_code AS draft_position_code,
    country_code AS draft_country_code,
    amateur_league AS draft_amateur_league,
    amateur_club AS draft_amateur_club,
    birth_date AS draft_birth_date,
    birth_date_source AS draft_birth_date_source,
    match_method
FROM draft_picks
WHERE player_id IS NOT NULL;

-- The analysis table filtered to the rookie-season proxy (see README).
CREATE VIEW rookie_seasons AS
SELECT *
FROM player_season_analysis
WHERE is_rookie_season = 1;
