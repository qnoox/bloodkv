-- %% [markdown]
-- # Who drinks all the coffee?
-- One year of a small café. Nothing has to be there for this: the first cell makes up its own data. With yours it would be `FROM 'sales.csv'`, or the keys of a server.
--
-- `bloodkv open examples/coffee.sql` shows this file as a page, and it still runs as a whole: `bloodkv sql < examples/coffee.sql`

-- %% Forty thousand cups {"fold":true}
CREATE OR REPLACE TABLE cups AS
SELECT DATE '2026-01-01' + (h % 365)::INTEGER AS day,
       (7 + (h >> 12) % 6 + (h >> 20) % 6) AS hour,
       ['espresso', 'filter', 'flat white', 'tea'][1 + ((h >> 30) % 9 / 2.7)::INTEGER] AS drink,
       2.2 + ((h >> 40) % 5) * 0.4 AS price
FROM (SELECT hash(i) >> 1 AS h FROM range(40000) r(i));

-- %% What sells, month by month {"chart":"stack","x":"month","y":["cups"],"by":"drink"}
SELECT date_trunc('month', day) AS month, drink, count(*) AS cups
FROM cups
GROUP BY ALL
ORDER BY ALL;

-- %% [markdown]
-- **Noon is the rush hour.** Whoever comes at three hardly has to wait.

-- %% When to have two people at the counter {"chart":"bar","x":"hour","y":["cups"]}
SELECT hour, count(*) AS cups
FROM cups
GROUP BY hour
ORDER BY hour;

-- %% The best day of each drink
SELECT drink, day, count(*) AS cups, round(sum(price), 2) AS earned
FROM cups
GROUP BY drink, day
QUALIFY row_number() OVER (PARTITION BY drink ORDER BY count(*) DESC, day) = 1
ORDER BY earned DESC;
