-- Mock e-commerce DB — MSSQL

CREATE TABLE customers (
    customer_id   INT IDENTITY(1,1) PRIMARY KEY,
    email         NVARCHAR(255) NOT NULL UNIQUE,
    first_name    NVARCHAR(100) NOT NULL,
    last_name     NVARCHAR(100) NOT NULL,
    phone         NVARCHAR(20) NULL,
    address       NVARCHAR(MAX) NULL,
    tc_kimlik_no  NVARCHAR(11) NULL,
    status        NVARCHAR(20) DEFAULT 'active' CHECK (status IN ('active','inactive','suspended')),
    created_at    DATETIME2 NOT NULL DEFAULT GETDATE(),
    updated_at    DATETIME2 NOT NULL DEFAULT GETDATE()
);

CREATE TABLE categories (
    category_id   INT IDENTITY(1,1) PRIMARY KEY,
    category_name NVARCHAR(100) NOT NULL,
    parent_id     INT NULL REFERENCES categories(category_id),
    is_active     BIT DEFAULT 1
);

CREATE TABLE products (
    product_id    INT IDENTITY(1,1) PRIMARY KEY,
    sku           NVARCHAR(50) NOT NULL UNIQUE,
    product_name  NVARCHAR(255) NOT NULL,
    category_id   INT NOT NULL REFERENCES categories(category_id),
    unit_price    DECIMAL(12,2) NOT NULL,
    stock_qty     INT NOT NULL DEFAULT 0,
    weight_kg     DECIMAL(6,2) NULL,
    is_deleted    BIT DEFAULT 0,
    created_at    DATETIME2 NOT NULL DEFAULT GETDATE(),
    updated_at    DATETIME2 NOT NULL DEFAULT GETDATE()
);

CREATE TABLE orders (
    order_id      INT IDENTITY(1,1) PRIMARY KEY,
    customer_id   INT NOT NULL REFERENCES customers(customer_id),
    order_date    DATETIME2 NOT NULL DEFAULT GETDATE(),
    status        NVARCHAR(30) DEFAULT 'pending'
                  CHECK (status IN ('pending','confirmed','shipped','delivered','cancelled')),
    total_amount  DECIMAL(14,2) NULL,
    shipping_fee  DECIMAL(10,2) DEFAULT 0,
    updated_at    DATETIME2 NOT NULL DEFAULT GETDATE()
);

CREATE TABLE order_items (
    item_id       INT IDENTITY(1,1) PRIMARY KEY,
    order_id      INT NOT NULL REFERENCES orders(order_id),
    product_id    INT NOT NULL REFERENCES products(product_id),
    quantity      INT NOT NULL CHECK (quantity > 0),
    unit_price    DECIMAL(12,2) NOT NULL,
    line_total    DECIMAL(14,2) NOT NULL
);

CREATE TABLE payments (
    payment_id    INT IDENTITY(1,1) PRIMARY KEY,
    order_id      INT NOT NULL REFERENCES orders(order_id),
    payment_date  DATETIME2 NOT NULL DEFAULT GETDATE(),
    method        NVARCHAR(30) NOT NULL CHECK (method IN ('credit_card','bank_transfer','cash_on_delivery')),
    amount        DECIMAL(14,2) NOT NULL,
    status        NVARCHAR(20) DEFAULT 'pending'
);
GO

CREATE INDEX idx_orders_customer ON orders(customer_id);
CREATE INDEX idx_products_category ON products(category_id);
CREATE INDEX idx_order_items_order ON order_items(order_id);
GO

-- Seed data
SET IDENTITY_INSERT categories ON;
INSERT INTO categories (category_id, category_name, parent_id, is_active) VALUES
  (1,'Elektronik',NULL,1),(2,'Giyim',NULL,1),(3,'Ev & Yasam',NULL,1),
  (4,'Telefon',1,1),(5,'Bilgisayar',1,1),(6,'Kadin Giyim',2,1),(7,'Erkek Giyim',2,1);
SET IDENTITY_INSERT categories OFF;
GO

SET IDENTITY_INSERT customers ON;
INSERT INTO customers (customer_id, email, first_name, last_name, phone, address, tc_kimlik_no, status) VALUES
  (1,'ali@example.com','Ali','Yilmaz','05321234567','Ankara, Cankaya','12345678901','active'),
  (2,'ayse@example.com','Ayse','Demir','05339876543','Istanbul, Kadikoy','23456789012','active'),
  (3,'mehmet@example.com','Mehmet','Kaya',NULL,NULL,NULL,'inactive'),
  (4,'zeynep@example.com','Zeynep','Celik','05551112233','Izmir, Bornova','34567890123','active'),
  (5,'can@example.com','Can','Ozkan','05444556677',NULL,NULL,'suspended');
SET IDENTITY_INSERT customers OFF;
GO

SET IDENTITY_INSERT products ON;
INSERT INTO products (product_id, sku, product_name, category_id, unit_price, stock_qty, weight_kg) VALUES
  (1,'PHONE-001','Akilli Telefon X',4,12999.99,150,0.18),
  (2,'PHONE-002','Akilli Telefon Y',4,8499.00,75,0.17),
  (3,'LAPTOP-001','Dizustu Bilgisayar A',5,24999.00,30,2.10),
  (4,'TSHIRT-001','Erkek Basic T-Shirt',7,299.90,500,0.15),
  (5,'DRESS-001','Kadin Yazlik Elbise',6,599.90,200,0.25),
  (6,'LAMP-001','Masa Lambasi',3,449.00,100,1.20);
SET IDENTITY_INSERT products OFF;
GO

SET IDENTITY_INSERT orders ON;
INSERT INTO orders (order_id, customer_id, order_date, status, total_amount, shipping_fee) VALUES
  (1,1,'2025-01-15 10:30:00','delivered',13449.99,0),
  (2,2,'2025-01-20 14:00:00','delivered',8798.90,29.90),
  (3,1,'2025-02-01 09:00:00','shipped',25298.90,0),
  (4,4,'2025-02-10 16:45:00','confirmed',899.80,19.90),
  (5,3,'2025-02-15 11:20:00','cancelled',299.90,29.90),
  (6,2,'2025-03-01 08:00:00','pending',12999.99,0),
  (7,5,'2025-03-05 12:00:00','pending',449.00,19.90);
SET IDENTITY_INSERT orders OFF;
GO

SET IDENTITY_INSERT order_items ON;
INSERT INTO order_items (item_id, order_id, product_id, quantity, unit_price, line_total) VALUES
  (1,1,1,1,12999.99,12999.99),(2,1,4,1,299.90,299.90),(3,1,6,1,449.00,449.00),
  (4,2,2,1,8499.00,8499.00),(5,2,4,1,299.90,299.90),
  (6,3,3,1,24999.00,24999.00),(7,3,4,1,299.90,299.90),
  (8,4,5,1,599.90,599.90),(9,4,4,1,299.90,299.90),
  (10,5,4,1,299.90,299.90),(11,6,1,1,12999.99,12999.99),(12,7,6,1,449.00,449.00);
SET IDENTITY_INSERT order_items OFF;
GO

SET IDENTITY_INSERT payments ON;
INSERT INTO payments (payment_id, order_id, payment_date, method, amount, status) VALUES
  (1,1,'2025-01-15 10:35:00','credit_card',13449.99,'completed'),
  (2,2,'2025-01-20 14:05:00','bank_transfer',8798.90,'completed'),
  (3,3,'2025-02-01 09:10:00','credit_card',25298.90,'completed'),
  (4,4,'2025-02-10 17:00:00','cash_on_delivery',899.80,'pending'),
  (5,6,'2025-03-01 08:05:00','credit_card',12999.99,'pending');
SET IDENTITY_INSERT payments OFF;
GO
