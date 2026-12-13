USE shop;
DESCRIBE TABLE items;
-- усі товари категорії, відсортовані за ціною
SELECT * FROM items WHERE category = 'phones';
SELECT * FROM items WHERE category = 'phones' ORDER BY price DESC;
-- за назвою
SELECT * FROM items WHERE category = 'phones' AND name = 'Galaxy S24';
-- ціна в проміжку
SELECT * FROM items WHERE category = 'phones' AND price >= 15000 AND price <= 35000;
-- ціна та виробник
SELECT * FROM items WHERE category = 'phones' AND price >= 15000 AND price <= 35000 AND producer = 'Samsung';
-- пошук по вмісту map
SELECT * FROM items WHERE category = 'phones' AND properties['ram'] = '8GB';
SELECT * FROM items WHERE category = 'phones' AND properties CONTAINS KEY 'battery';

DESCRIBE TABLE orders;
-- замовлення клієнта, відсортовані за часом
SELECT * FROM orders WHERE customer = 'Ivan Petrenko';
-- загальна сума замовлень кожного клієнта
SELECT customer, SUM(total) AS total_sum FROM orders GROUP BY customer;
-- час запису вартості кожного замовлення
SELECT customer, order_id, total, WRITETIME(total) FROM orders;
