
DROP TABLE IF EXISTS tags;
DROP TABLE IF EXISTS views;
DROP TABLE IF EXISTS films;

CREATE TABLE films (
    id           INTEGER PRIMARY KEY,
    title        TEXT    NOT NULL,
    year         INTEGER NOT NULL CHECK (year BETWEEN 1890 AND 2100),
    director     TEXT    NOT NULL DEFAULT 'невідомо',
    duration_min INTEGER CHECK (duration_min IS NULL OR duration_min > 0)
);

CREATE TABLE views (
    id        INTEGER PRIMARY KEY,
    film_id   INTEGER NOT NULL REFERENCES films(id),
    viewed_on TEXT    NOT NULL,
    cinema    TEXT    NOT NULL,
    viewers   INTEGER NOT NULL CHECK (viewers > 0)
);

CREATE TABLE tags (
    id      INTEGER PRIMARY KEY,
    film_id INTEGER NOT NULL REFERENCES films(id),
    tag     TEXT    NOT NULL,
    kind    TEXT    NOT NULL CHECK (kind IN ('жанр', 'тема', 'настрій')),
    weight  INTEGER NOT NULL DEFAULT 1 CHECK (weight > 0)
);

CREATE INDEX idx_views_film ON views(film_id);
CREATE INDEX idx_tags_film  ON tags(film_id);
