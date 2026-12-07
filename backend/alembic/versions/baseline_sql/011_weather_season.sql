CREATE TABLE IF NOT EXISTS world_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    game_date DATE NOT NULL,
    weather TEXT NOT NULL CHECK (weather IN ('sunny','cloudy','rain','snow','fog')),
    weather_seed BIGINT NOT NULL,
    season TEXT NOT NULL CHECK (season IN ('spring','summer','autumn','winter')),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Same UTC anchor, 12x clock, SHA256 and salt as the rule service.
-- PostgreSQL 16 provides sha256(bytea); no extension or environment salt required.
WITH game_day AS (
    SELECT DATE '2026-01-01' + floor(
        (extract(epoch FROM transaction_timestamp()) - 1767225600) * 12 / 86400
    )::integer AS day
), seeded AS (
    SELECT day, ('x' || substr(encode(sha256(convert_to(day::text || ':1110', 'UTF8')), 'hex'), 1, 8))::bit(32)::bigint AS seed,
        CASE WHEN extract(month FROM day) IN (3,4,5) THEN 'spring'
             WHEN extract(month FROM day) IN (6,7,8) THEN 'summer'
             WHEN extract(month FROM day) IN (9,10,11) THEN 'autumn'
             ELSE 'winter' END AS season
    FROM game_day
), weighted AS (
    SELECT *, CASE season WHEN 'spring' THEN ARRAY[45,70,95,95]
                         WHEN 'summer' THEN ARRAY[55,75,95,95]
                         WHEN 'autumn' THEN ARRAY[40,70,90,90]
                         ELSE ARRAY[35,60,65,95] END AS limits
    FROM seeded
)
INSERT INTO world_state(id, game_date, weather, weather_seed, season)
SELECT 1, day, CASE WHEN seed % 100 < limits[1] THEN 'sunny'
                   WHEN seed % 100 < limits[2] THEN 'cloudy'
                   WHEN seed % 100 < limits[3] THEN 'rain'
                   WHEN seed % 100 < limits[4] THEN 'snow'
                   ELSE 'fog' END, seed, season
FROM weighted
ON CONFLICT (id) DO NOTHING;
