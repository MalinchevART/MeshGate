-- №27: готовност за PKI — личните съобщения с PKI се броят като непрозрачни (без разшифроване);
-- флагът позволява фасет „PKI“ в „Пакети“ и защитата pki_private на моста.
ALTER TABLE packets ADD COLUMN IF NOT EXISTS pki boolean NOT NULL DEFAULT false;
CREATE INDEX IF NOT EXISTS packets_pki_idx ON packets (ts DESC) WHERE pki;
