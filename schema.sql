-- Prediction unit: one driver in one race. Target: points scored.
 
DROP TABLE IF EXISTS dim_circuit          CASCADE;
DROP TABLE IF EXISTS dim_driver           CASCADE;
DROP TABLE IF EXISTS dim_race             CASCADE;
DROP TABLE IF EXISTS fact_race_result     CASCADE;
DROP TABLE IF EXISTS fact_driver_standing CASCADE;
DROP TABLE IF EXISTS fact_weather         CASCADE;
DROP TABLE IF EXISTS ml_features_race_outcome CASCADE;
DROP TABLE IF EXISTS predictions CASCADE;
DROP TABLE IF EXISTS ai_summaries         CASCADE;

-- dimension tables


CREATE TABLE dim_circuit(
    circuit_id INT PRIMARY KEY,
    circuit_ref TEXT UNIQUE NOT NULL,
    circuit_name TEXT NOT NULL,
    locality TEXT,
    country TEXT,
    latitude NUMERIC(9,6) NOT NULL,
    longitude NUMERIC(9,6) NOT NULL
);

CREATE TABLE dim_driver(
    driver_id INT PRIMARY KEY,
    driver_ref TEXT UNIQUE NOT NULL,
    driver_code TEXT,
    full_name TEXT NOT NULL,
    date_of_birth DATE,
    nationality TEXT
);

CREATE TABLE dim_race(
    race_id INT PRIMARY KEY,
    season_year INT NOT NULL,
    round INT NOT NULL,
    circuit_id INT NOT NULL,
    race_name TEXT NOT NULL,
    race_date DATE NOT NULL,
    FOREIGN KEY (circuit_id) REFERENCES dim_circuit(circuit_id)
);


-- fact tables 

CREATE TABLE fact_race_result(
    race_id INT NOT NULL,
    driver_id INT NOT NULL,
    grid_position INT NOT NULL,
    finishing_position INT NOT NULL,
    points NUMERIC(5,2) NOT NULL,
    fastest_lap_time INTERVAL,
    result_id INT PRIMARY KEY,
    is_dnf BOOLEAN NOT NULL,
    UNIQUE (race_id, driver_id),
    FOREIGN KEY (race_id) REFERENCES dim_race(race_id),
    FOREIGN KEY (driver_id) REFERENCES dim_driver(driver_id)
);

CREATE TABLE fact_driver_standing(
    standing_id INT PRIMARY KEY,
    race_id INT NOT NULL,
    driver_id INT NOT NULL,
    position_after INT NOT NULL,
    points_after NUMERIC(5,2) NOT NULL,
    wins_after INT NOT NULL,
    UNIQUE (race_id, driver_id),
    FOREIGN KEY (race_id) REFERENCES dim_race(race_id),
    FOREIGN KEY (driver_id) REFERENCES dim_driver(driver_id)
);

CREATE TABLE fact_weather(
    weather_id INT PRIMARY KEY,
    race_id INT NOT NULL,
    temperature NUMERIC(5,2),
    humidity NUMERIC(5,2),
    wind_speed NUMERIC(5,2),
    precipitation NUMERIC(5,2),
    weather_condition TEXT,
    UNIQUE (race_id),
    FOREIGN KEY (race_id) REFERENCES dim_race(race_id)
);

-- ML Feature Table

CREATE TABLE ml_features_race_outcome(
    feature_id INT PRIMARY KEY,
    race_id INT NOT NULL,
    driver_id INT NOT NULL,
    season_year INT NOT NULL,
    round INT NOT NULL,
    target_points NUMERIC(5,2) NOT NULL,
    grid_position INT NOT NULL,
    driver_points_before_race NUMERIC(7,2) NOT NULL,
    driver_avg_points_last_3_before_race NUMERIC(5,2) NOT NULL,
    driver_starts_before_race INT NOT NULL,
    sprint_weekend BOOLEAN NOT NULL,
    race_month_01 BOOLEAN NOT NULL,
    race_month_02 BOOLEAN NOT NULL,
    race_month_03 BOOLEAN NOT NULL,
    race_month_04 BOOLEAN NOT NULL,
    race_month_05 BOOLEAN NOT NULL,
    race_month_06 BOOLEAN NOT NULL,
    race_month_07 BOOLEAN NOT NULL,
    race_month_08 BOOLEAN NOT NULL,
    race_month_09 BOOLEAN NOT NULL,
    race_month_10 BOOLEAN NOT NULL,
    race_month_11 BOOLEAN NOT NULL,
    race_month_12 BOOLEAN NOT NULL,
    split TEXT NOT NULL CHECK (split IN ('train', 'validate', 'test')),
    UNIQUE (race_id, driver_id),
    FOREIGN KEY (race_id) REFERENCES dim_race(race_id),
    FOREIGN KEY (driver_id) REFERENCES dim_driver(driver_id)
);

CREATE TABLE predictions(
    result_id INT PRIMARY KEY
        REFERENCES fact_race_result(result_id) ON DELETE CASCADE,
    split TEXT NOT NULL CHECK (split IN ('train', 'validate', 'test')),
    actual NUMERIC(5,2) NOT NULL,
    predicted NUMERIC(10,6) NOT NULL,
    error NUMERIC(10,6) NOT NULL,
    model_name TEXT NOT NULL
);

CREATE TABLE ai_summaries(
    result_id INT PRIMARY KEY
        REFERENCES fact_race_result(result_id) ON DELETE CASCADE,
    summary TEXT NOT NULL,
    model_name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

