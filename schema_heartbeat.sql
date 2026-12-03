-- Cloud Flash Sale System - v2 addition: live instance monitor
-- Safe to run on an existing database: it only adds a new table and does NOT touch orders or products.

USE flashsale;

CREATE TABLE IF NOT EXISTS instance_heartbeats (
  instance_id     VARCHAR(32)  NOT NULL,
  worker_pid      INT          NOT NULL,
  az              VARCHAR(32)  NOT NULL,
  started_at      TIMESTAMP(3) NOT NULL,
  last_seen       TIMESTAMP(3) NOT NULL,
  requests_served BIGINT       NOT NULL DEFAULT 0,
  recent_rps      DOUBLE       NOT NULL DEFAULT 0,
  PRIMARY KEY (instance_id, worker_pid),
  KEY idx_last_seen (last_seen)
) ENGINE=InnoDB;
