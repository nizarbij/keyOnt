CREATE OR REPLACE TABLE shop.core.customers (
    customer_id NUMBER NOT NULL PRIMARY KEY,
    email VARCHAR COMMENT 'Contact email',
    region VARCHAR
) COMMENT = 'One row per customer';
CREATE OR REPLACE TABLE shop.core.orders (
    order_id NUMBER NOT NULL,
    customer_id NUMBER REFERENCES shop.core.customers (customer_id),
    amount NUMBER(12,2),
    CONSTRAINT pk_orders PRIMARY KEY (order_id)
);
COMMENT ON COLUMN shop.core.orders.amount IS 'Order amount in CAD';
ALTER TABLE shop.core.customers MODIFY COLUMN email SET MASKING POLICY governance.policies.mask_email;
ALTER TABLE shop.core.orders ADD ROW ACCESS POLICY governance.policies.by_region ON (customer_id);
