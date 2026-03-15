-- Mock e-commerce DB — PostgreSQL

CREATE TABLE customers (
    customer_id   SERIAL PRIMARY KEY,
    email         VARCHAR(255) NOT NULL UNIQUE,
    first_name    VARCHAR(100) NOT NULL,
    last_name     VARCHAR(100) NOT NULL,
    phone         VARCHAR(20),
    address       TEXT,
    tc_kimlik_no  VARCHAR(11),
    status        VARCHAR(20) DEFAULT 'active' CHECK (status IN ('active','inactive','suspended')),
    created_at    TIMESTAMP NOT NULL DEFAULT now(),
    updated_at    TIMESTAMP NOT NULL DEFAULT now()
);
COMMENT ON TABLE  customers IS 'Musteri ana tablosu';
COMMENT ON COLUMN customers.tc_kimlik_no IS 'TC Kimlik Numarasi (PII)';

CREATE TABLE categories (
    category_id   SERIAL PRIMARY KEY,
    category_name VARCHAR(100) NOT NULL,
    parent_id     INT REFERENCES categories(category_id),
    is_active     BOOLEAN DEFAULT true
);

CREATE TABLE products (
    product_id    SERIAL PRIMARY KEY,
    sku           VARCHAR(50) NOT NULL UNIQUE,
    product_name  VARCHAR(255) NOT NULL,
    category_id   INT NOT NULL REFERENCES categories(category_id),
    unit_price    NUMERIC(12,2) NOT NULL,
    stock_qty     INT NOT NULL DEFAULT 0,
    weight_kg     NUMERIC(6,2),
    is_deleted    BOOLEAN DEFAULT false,
    created_at    TIMESTAMP NOT NULL DEFAULT now(),
    updated_at    TIMESTAMP NOT NULL DEFAULT now()
);

CREATE TABLE orders (
    order_id      SERIAL PRIMARY KEY,
    customer_id   INT NOT NULL REFERENCES customers(customer_id),
    order_date    TIMESTAMP NOT NULL DEFAULT now(),
    status        VARCHAR(30) DEFAULT 'pending'
                  CHECK (status IN ('pending','confirmed','shipped','delivered','cancelled')),
    total_amount  NUMERIC(14,2),
    shipping_fee  NUMERIC(10,2) DEFAULT 0,
    updated_at    TIMESTAMP NOT NULL DEFAULT now()
);

CREATE TABLE order_items (
    item_id       SERIAL PRIMARY KEY,
    order_id      INT NOT NULL REFERENCES orders(order_id),
    product_id    INT NOT NULL REFERENCES products(product_id),
    quantity      INT NOT NULL CHECK (quantity > 0),
    unit_price    NUMERIC(12,2) NOT NULL,
    line_total    NUMERIC(14,2) NOT NULL
);

CREATE TABLE payments (
    payment_id    SERIAL PRIMARY KEY,
    order_id      INT NOT NULL REFERENCES orders(order_id),
    payment_date  TIMESTAMP NOT NULL DEFAULT now(),
    method        VARCHAR(30) NOT NULL CHECK (method IN ('credit_card','bank_transfer','cash_on_delivery')),
    amount        NUMERIC(14,2) NOT NULL,
    status        VARCHAR(20) DEFAULT 'pending'
);

CREATE INDEX idx_orders_customer ON orders(customer_id);
CREATE INDEX idx_products_category ON products(category_id);
CREATE INDEX idx_order_items_order ON order_items(order_id);

-- Seed data
INSERT INTO categories (category_name, parent_id, is_active) VALUES
  ('Elektronik', NULL, true), ('Giyim', NULL, true), ('Ev & Yasam', NULL, true),
  ('Telefon', 1, true), ('Bilgisayar', 1, true), ('Kadin Giyim', 2, true), ('Erkek Giyim', 2, true);

INSERT INTO customers (email, first_name, last_name, phone, address, tc_kimlik_no, status) VALUES
  ('ali@example.com','Ali','Yilmaz','05321234567','Ankara, Cankaya','12345678901','active'),
  ('ayse@example.com','Ayse','Demir','05339876543','Istanbul, Kadikoy','23456789012','active'),
  ('mehmet@example.com','Mehmet','Kaya',NULL,NULL,NULL,'inactive'),
  ('zeynep@example.com','Zeynep','Celik','05551112233','Izmir, Bornova','34567890123','active'),
  ('can@example.com','Can','Ozkan','05444556677',NULL,NULL,'suspended');

INSERT INTO products (sku, product_name, category_id, unit_price, stock_qty, weight_kg) VALUES
  ('PHONE-001','Akilli Telefon X',4,12999.99,150,0.18),
  ('PHONE-002','Akilli Telefon Y',4,8499.00,75,0.17),
  ('LAPTOP-001','Dizustu Bilgisayar A',5,24999.00,30,2.10),
  ('TSHIRT-001','Erkek Basic T-Shirt',7,299.90,500,0.15),
  ('DRESS-001','Kadin Yazlik Elbise',6,599.90,200,0.25),
  ('LAMP-001','Masa Lambasi',3,449.00,100,1.20);

INSERT INTO orders (customer_id, order_date, status, total_amount, shipping_fee) VALUES
  (1,'2025-01-15 10:30:00','delivered',13449.99,0),
  (2,'2025-01-20 14:00:00','delivered',8798.90,29.90),
  (1,'2025-02-01 09:00:00','shipped',25298.90,0),
  (4,'2025-02-10 16:45:00','confirmed',899.80,19.90),
  (3,'2025-02-15 11:20:00','cancelled',299.90,29.90),
  (2,'2025-03-01 08:00:00','pending',12999.99,0),
  (5,'2025-03-05 12:00:00','pending',449.00,19.90);

INSERT INTO order_items (order_id, product_id, quantity, unit_price, line_total) VALUES
  (1,1,1,12999.99,12999.99),(1,4,1,299.90,299.90),(1,6,1,449.00,449.00),
  (2,2,1,8499.00,8499.00),(2,4,1,299.90,299.90),
  (3,3,1,24999.00,24999.00),(3,4,1,299.90,299.90),
  (4,5,1,599.90,599.90),(4,4,1,299.90,299.90),
  (5,4,1,299.90,299.90),(6,1,1,12999.99,12999.99),(7,6,1,449.00,449.00);

INSERT INTO payments (order_id, payment_date, method, amount, status) VALUES
  (1,'2025-01-15 10:35:00','credit_card',13449.99,'completed'),
  (2,'2025-01-20 14:05:00','bank_transfer',8798.90,'completed'),
  (3,'2025-02-01 09:10:00','credit_card',25298.90,'completed'),
  (4,'2025-02-10 17:00:00','cash_on_delivery',899.80,'pending'),
  (6,'2025-03-01 08:05:00','credit_card',12999.99,'pending');
