-- Mock e-commerce DB — Oracle (runs as SYS on CDB, switch to PDB)
ALTER SESSION SET CONTAINER = XEPDB1;

-- Create test user
CREATE USER testuser IDENTIFIED BY "Test1234!"
  DEFAULT TABLESPACE users TEMPORARY TABLESPACE temp
  QUOTA UNLIMITED ON users;
GRANT CONNECT, RESOURCE, CREATE TABLE, CREATE SEQUENCE TO testuser;

-- Create tables as testuser via proxy: SYS creates them then grants
-- Actually: create in testuser schema directly
ALTER SESSION SET CURRENT_SCHEMA = testuser;

CREATE TABLE customers (
    customer_id   NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email         VARCHAR2(255) NOT NULL UNIQUE,
    first_name    VARCHAR2(100) NOT NULL,
    last_name     VARCHAR2(100) NOT NULL,
    phone         VARCHAR2(20),
    address       VARCHAR2(4000),
    tc_kimlik_no  VARCHAR2(11),
    status        VARCHAR2(20) DEFAULT 'active' CHECK (status IN ('active','inactive','suspended')),
    created_at    TIMESTAMP DEFAULT SYSTIMESTAMP NOT NULL,
    updated_at    TIMESTAMP DEFAULT SYSTIMESTAMP NOT NULL
);

COMMENT ON TABLE  customers IS 'Musteri ana tablosu';
COMMENT ON COLUMN customers.tc_kimlik_no IS 'TC Kimlik Numarasi (PII)';

CREATE TABLE categories (
    category_id   NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    category_name VARCHAR2(100) NOT NULL,
    parent_id     NUMBER REFERENCES categories(category_id),
    is_active     NUMBER(1) DEFAULT 1
);

CREATE TABLE products (
    product_id    NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sku           VARCHAR2(50) NOT NULL UNIQUE,
    product_name  VARCHAR2(255) NOT NULL,
    category_id   NUMBER NOT NULL REFERENCES categories(category_id),
    unit_price    NUMBER(12,2) NOT NULL,
    stock_qty     NUMBER NOT NULL,
    weight_kg     NUMBER(6,2),
    is_deleted    NUMBER(1) DEFAULT 0,
    created_at    TIMESTAMP DEFAULT SYSTIMESTAMP NOT NULL,
    updated_at    TIMESTAMP DEFAULT SYSTIMESTAMP NOT NULL
);

CREATE TABLE orders (
    order_id      NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id   NUMBER NOT NULL REFERENCES customers(customer_id),
    order_date    TIMESTAMP DEFAULT SYSTIMESTAMP NOT NULL,
    status        VARCHAR2(30) DEFAULT 'pending' CHECK (status IN ('pending','confirmed','shipped','delivered','cancelled')),
    total_amount  NUMBER(14,2),
    shipping_fee  NUMBER(10,2) DEFAULT 0,
    updated_at    TIMESTAMP DEFAULT SYSTIMESTAMP NOT NULL
);

CREATE TABLE order_items (
    item_id       NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id      NUMBER NOT NULL REFERENCES orders(order_id),
    product_id    NUMBER NOT NULL REFERENCES products(product_id),
    quantity      NUMBER NOT NULL CHECK (quantity > 0),
    unit_price    NUMBER(12,2) NOT NULL,
    line_total    NUMBER(14,2) NOT NULL
);

CREATE TABLE payments (
    payment_id    NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id      NUMBER NOT NULL REFERENCES orders(order_id),
    payment_date  TIMESTAMP DEFAULT SYSTIMESTAMP NOT NULL,
    method        VARCHAR2(30) NOT NULL CHECK (method IN ('credit_card','bank_transfer','cash_on_delivery')),
    amount        NUMBER(14,2) NOT NULL,
    status        VARCHAR2(20) DEFAULT 'pending'
);

CREATE INDEX idx_orders_customer ON orders(customer_id);
CREATE INDEX idx_products_category ON products(category_id);
CREATE INDEX idx_order_items_order ON order_items(order_id);

-- Seed categories
INSERT INTO categories (category_name, parent_id, is_active) VALUES ('Elektronik', NULL, 1);
INSERT INTO categories (category_name, parent_id, is_active) VALUES ('Giyim', NULL, 1);
INSERT INTO categories (category_name, parent_id, is_active) VALUES ('Ev Yasam', NULL, 1);
INSERT INTO categories (category_name, parent_id, is_active) VALUES ('Telefon', 1, 1);
INSERT INTO categories (category_name, parent_id, is_active) VALUES ('Bilgisayar', 1, 1);
INSERT INTO categories (category_name, parent_id, is_active) VALUES ('Kadin Giyim', 2, 1);
INSERT INTO categories (category_name, parent_id, is_active) VALUES ('Erkek Giyim', 2, 1);

-- Seed customers
INSERT INTO customers (email, first_name, last_name, phone, address, tc_kimlik_no, status) VALUES ('ali@example.com','Ali','Yilmaz','05321234567','Ankara Cankaya','12345678901','active');
INSERT INTO customers (email, first_name, last_name, phone, address, tc_kimlik_no, status) VALUES ('ayse@example.com','Ayse','Demir','05339876543','Istanbul Kadikoy','23456789012','active');
INSERT INTO customers (email, first_name, last_name, phone, address, tc_kimlik_no, status) VALUES ('mehmet@example.com','Mehmet','Kaya',NULL,NULL,NULL,'inactive');
INSERT INTO customers (email, first_name, last_name, phone, address, tc_kimlik_no, status) VALUES ('zeynep@example.com','Zeynep','Celik','05551112233','Izmir Bornova','34567890123','active');
INSERT INTO customers (email, first_name, last_name, phone, address, tc_kimlik_no, status) VALUES ('can@example.com','Can','Ozkan','05444556677',NULL,NULL,'suspended');

-- Seed products
INSERT INTO products (sku, product_name, category_id, unit_price, stock_qty, weight_kg) VALUES ('PHONE-001','Akilli Telefon X',4,12999.99,150,0.18);
INSERT INTO products (sku, product_name, category_id, unit_price, stock_qty, weight_kg) VALUES ('PHONE-002','Akilli Telefon Y',4,8499.00,75,0.17);
INSERT INTO products (sku, product_name, category_id, unit_price, stock_qty, weight_kg) VALUES ('LAPTOP-001','Dizustu Bilgisayar A',5,24999.00,30,2.10);
INSERT INTO products (sku, product_name, category_id, unit_price, stock_qty, weight_kg) VALUES ('TSHIRT-001','Erkek Basic T-Shirt',7,299.90,500,0.15);
INSERT INTO products (sku, product_name, category_id, unit_price, stock_qty, weight_kg) VALUES ('DRESS-001','Kadin Yazlik Elbise',6,599.90,200,0.25);
INSERT INTO products (sku, product_name, category_id, unit_price, stock_qty, weight_kg) VALUES ('LAMP-001','Masa Lambasi',3,449.00,100,1.20);

-- Seed orders
INSERT INTO orders (customer_id, order_date, status, total_amount, shipping_fee) VALUES (1,TIMESTAMP '2025-01-15 10:30:00','delivered',13449.99,0);
INSERT INTO orders (customer_id, order_date, status, total_amount, shipping_fee) VALUES (2,TIMESTAMP '2025-01-20 14:00:00','delivered',8798.90,29.90);
INSERT INTO orders (customer_id, order_date, status, total_amount, shipping_fee) VALUES (1,TIMESTAMP '2025-02-01 09:00:00','shipped',25298.90,0);
INSERT INTO orders (customer_id, order_date, status, total_amount, shipping_fee) VALUES (4,TIMESTAMP '2025-02-10 16:45:00','confirmed',899.80,19.90);
INSERT INTO orders (customer_id, order_date, status, total_amount, shipping_fee) VALUES (3,TIMESTAMP '2025-02-15 11:20:00','cancelled',299.90,29.90);
INSERT INTO orders (customer_id, order_date, status, total_amount, shipping_fee) VALUES (2,TIMESTAMP '2025-03-01 08:00:00','pending',12999.99,0);
INSERT INTO orders (customer_id, order_date, status, total_amount, shipping_fee) VALUES (5,TIMESTAMP '2025-03-05 12:00:00','pending',449.00,19.90);

-- Seed order_items
INSERT INTO order_items (order_id, product_id, quantity, unit_price, line_total) VALUES (1,1,1,12999.99,12999.99);
INSERT INTO order_items (order_id, product_id, quantity, unit_price, line_total) VALUES (1,4,1,299.90,299.90);
INSERT INTO order_items (order_id, product_id, quantity, unit_price, line_total) VALUES (1,6,1,449.00,449.00);
INSERT INTO order_items (order_id, product_id, quantity, unit_price, line_total) VALUES (2,2,1,8499.00,8499.00);
INSERT INTO order_items (order_id, product_id, quantity, unit_price, line_total) VALUES (2,4,1,299.90,299.90);
INSERT INTO order_items (order_id, product_id, quantity, unit_price, line_total) VALUES (3,3,1,24999.00,24999.00);
INSERT INTO order_items (order_id, product_id, quantity, unit_price, line_total) VALUES (3,4,1,299.90,299.90);
INSERT INTO order_items (order_id, product_id, quantity, unit_price, line_total) VALUES (4,5,1,599.90,599.90);
INSERT INTO order_items (order_id, product_id, quantity, unit_price, line_total) VALUES (4,4,1,299.90,299.90);
INSERT INTO order_items (order_id, product_id, quantity, unit_price, line_total) VALUES (5,4,1,299.90,299.90);
INSERT INTO order_items (order_id, product_id, quantity, unit_price, line_total) VALUES (6,1,1,12999.99,12999.99);
INSERT INTO order_items (order_id, product_id, quantity, unit_price, line_total) VALUES (7,6,1,449.00,449.00);

-- Seed payments
INSERT INTO payments (order_id, payment_date, method, amount, status) VALUES (1,TIMESTAMP '2025-01-15 10:35:00','credit_card',13449.99,'completed');
INSERT INTO payments (order_id, payment_date, method, amount, status) VALUES (2,TIMESTAMP '2025-01-20 14:05:00','bank_transfer',8798.90,'completed');
INSERT INTO payments (order_id, payment_date, method, amount, status) VALUES (3,TIMESTAMP '2025-02-01 09:10:00','credit_card',25298.90,'completed');
INSERT INTO payments (order_id, payment_date, method, amount, status) VALUES (4,TIMESTAMP '2025-02-10 17:00:00','cash_on_delivery',899.80,'pending');
INSERT INTO payments (order_id, payment_date, method, amount, status) VALUES (6,TIMESTAMP '2025-03-01 08:05:00','credit_card',12999.99,'pending');

COMMIT;
