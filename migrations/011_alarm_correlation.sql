-- Preserve alarm parent and original filler identifiers; no inferred correlation.
ALTER TABLE observation_groups
    ADD COLUMN obr_filler_order_raw TEXT,
    ADD COLUMN obr_parent_raw TEXT;
