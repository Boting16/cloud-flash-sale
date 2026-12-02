-- Cloud Flash Sale System - Database Schema
-- 注意：執行此檔案會刪除並重建資料表，所有訂單資料都會被清除

CREATE DATABASE IF NOT EXISTS flashsale
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_unicode_ci;

USE flashsale;

DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS products;

-- 商品與庫存
CREATE TABLE products (
  product_id    INT           NOT NULL,
  name          VARCHAR(100)  NOT NULL,
  price         DECIMAL(10,2) NOT NULL,
  stock         INT           NOT NULL,
  initial_stock INT           NOT NULL,
  PRIMARY KEY (product_id),
  CONSTRAINT chk_stock_non_negative CHECK (stock >= 0)
) ENGINE=InnoDB;

-- 訂單
CREATE TABLE orders (
  order_id    BIGINT       NOT NULL AUTO_INCREMENT,
  request_id  VARCHAR(64)  NOT NULL,
  product_id  INT          NOT NULL,
  user_id     VARCHAR(64)  NOT NULL,
  instance_id VARCHAR(32)  NOT NULL,
  created_at  TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (order_id),
  UNIQUE KEY uk_request_id (request_id),
  KEY idx_product_id (product_id),
  CONSTRAINT fk_orders_product FOREIGN KEY (product_id) REFERENCES products (product_id)
) ENGINE=InnoDB;

-- 初始資料：限量商品，庫存 100
INSERT INTO products (product_id, name, price, stock, initial_stock)
VALUES (1, 'Limited Edition Sneakers', 2999.00, 100, 100);