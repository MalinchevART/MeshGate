-- Е0.1: четири нови колони в ухото. ALTER на дяловата таблица минава през
-- всички дялове (и бъдещите ги наследяват). `to` е запазена дума → to_node.
ALTER TABLE packet_obs
    ADD COLUMN IF NOT EXISTS relay_node smallint,
    ADD COLUMN IF NOT EXISTS next_hop   smallint,
    ADD COLUMN IF NOT EXISTS rx_time    timestamptz,
    ADD COLUMN IF NOT EXISTS to_node    bigint;
