BEGIN;
CREATE TABLE IF NOT EXISTS garden_plots (
    id BIGSERIAL PRIMARY KEY,
    region TEXT NOT NULL CHECK (region IN ('meadow','orchard')),
    plot_index INTEGER NOT NULL CHECK (plot_index BETWEEN 0 AND 5),
    crop TEXT CHECK (crop IN ('apple','carrot','seed','berry','grass')),
    planted_by TEXT,
    planted_game_date DATE,
    ready_game_date DATE,
    state TEXT NOT NULL DEFAULT 'empty' CHECK (state IN ('empty','growing','ready')),
    progress REAL NOT NULL DEFAULT 0 CHECK (progress >= 0),
    last_growth_game_date DATE,
    remaining INTEGER NOT NULL DEFAULT 0 CHECK (remaining >= 0),
    UNIQUE (region, plot_index)
);
CREATE TABLE IF NOT EXISTS garden_daily_plantings (
    visitor_key TEXT NOT NULL,
    game_date DATE NOT NULL,
    count INTEGER NOT NULL DEFAULT 0 CHECK (count BETWEEN 0 AND 3),
    PRIMARY KEY (visitor_key, game_date)
);
INSERT INTO garden_plots(region,plot_index)
SELECT region, i FROM unnest(ARRAY['meadow','orchard']) AS region CROSS JOIN generate_series(0,5) AS i
ON CONFLICT (region,plot_index) DO NOTHING;
COMMIT;
