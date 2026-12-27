-- Нови видове канали (Viber, Slack, Teams, Signal, SMS, MQTT тема, Home Assistant): разширява CHECK за kind
ALTER TABLE notification_channels DROP CONSTRAINT IF EXISTS notification_channels_kind_check;
ALTER TABLE notification_channels
  ADD CONSTRAINT notification_channels_kind_check
  CHECK (kind IN ('telegram','email','webhook','whatsapp','ntfy','gotify','pushover','discord','matrix','apprise','viber','slack','teams','signal','sms','mqtt','homeassistant'));
