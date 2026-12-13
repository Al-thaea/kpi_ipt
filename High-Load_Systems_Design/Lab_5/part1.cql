-- Keyspace з найпростішою стратегією реплікації
CREATE KEYSPACE IF NOT EXISTS shop
  WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1};
USE shop;

-- Товари: category — partition key, price — clustering (сортування за ціною)
CREATE TABLE IF NOT EXISTS items (
    category   text,
    price      int,
    id         int,
    name       text,
    producer   text,
    properties map<text, text>,
    PRIMARY KEY ((category), price, id)
) WITH CLUSTERING ORDER BY (price ASC, id ASC);

-- Індекси SAI (Materialized Views у Cassandra 5.0 експериментальні й вимкнені за замовчуванням)
CREATE INDEX IF NOT EXISTS items_name_idx     ON items (name)              USING 'sai';
CREATE INDEX IF NOT EXISTS items_producer_idx ON items (producer)          USING 'sai';
CREATE INDEX IF NOT EXISTS items_price_idx    ON items (price)             USING 'sai';
CREATE INDEX IF NOT EXISTS items_props_idx    ON items (ENTRIES(properties)) USING 'sai';
CREATE INDEX IF NOT EXISTS items_propkeys_idx ON items (KEYS(properties))  USING 'sai';

INSERT INTO items (category, price, id, name, producer, properties) VALUES ('phones', 18999, 1, 'Galaxy A55', 'Samsung', {'ram': '8GB', 'storage': '256GB', 'color': 'navy'});
INSERT INTO items (category, price, id, name, producer, properties) VALUES ('phones', 41999, 2, 'iPhone 15', 'Apple', {'storage': '128GB', 'color': 'black'});
INSERT INTO items (category, price, id, name, producer, properties) VALUES ('phones', 12499, 3, 'Redmi Note 13', 'Xiaomi', {'ram': '8GB', 'storage': '256GB', 'battery': '5000mAh'});
INSERT INTO items (category, price, id, name, producer, properties) VALUES ('phones', 33999, 4, 'Galaxy S24', 'Samsung', {'ram': '8GB', 'storage': '128GB', 'color': 'black'});
INSERT INTO items (category, price, id, name, producer, properties) VALUES ('laptops', 52999, 5, 'MacBook Air M3', 'Apple', {'ram': '16GB', 'cpu': 'M3', 'screen': '13.6'});
INSERT INTO items (category, price, id, name, producer, properties) VALUES ('laptops', 28999, 6, 'IdeaPad Slim 3', 'Lenovo', {'ram': '16GB', 'cpu': 'Ryzen 5', 'screen': '15.6'});
INSERT INTO items (category, price, id, name, producer, properties) VALUES ('tv', 24999, 7, 'Crystal UHD 55', 'Samsung', {'diagonal': '55', 'resolution': '4K'});
INSERT INTO items (category, price, id, name, producer, properties) VALUES ('tv', 15999, 8, 'Android TV 43', 'Xiaomi', {'diagonal': '43', 'resolution': '4K', 'smart_tv': 'Android'});

-- Замовлення: customer — partition key, order_date — clustering (сортування за часом)
CREATE TABLE IF NOT EXISTS orders (
    customer   text,
    order_date timestamp,
    order_id   int,
    item_ids   list<int>,
    total      int,
    PRIMARY KEY ((customer), order_date, order_id)
) WITH CLUSTERING ORDER BY (order_date DESC, order_id ASC);

INSERT INTO orders (customer, order_date, order_id, item_ids, total) VALUES ('Ivan Petrenko', '2026-11-02 10:15:00', 101, [1, 7], 43998);
INSERT INTO orders (customer, order_date, order_id, item_ids, total) VALUES ('Ivan Petrenko', '2026-11-20 18:40:00', 102, [3], 12499);
INSERT INTO orders (customer, order_date, order_id, item_ids, total) VALUES ('Ivan Petrenko', '2026-12-05 09:05:00', 103, [6, 8], 44998);
INSERT INTO orders (customer, order_date, order_id, item_ids, total) VALUES ('Olena Kovalenko', '2026-11-11 12:00:00', 201, [2], 41999);
INSERT INTO orders (customer, order_date, order_id, item_ids, total) VALUES ('Olena Kovalenko', '2026-12-01 16:30:00', 202, [5], 52999);
INSERT INTO orders (customer, order_date, order_id, item_ids, total) VALUES ('Taras Shevchuk', '2026-12-10 20:45:00', 301, [4, 1], 52998);
