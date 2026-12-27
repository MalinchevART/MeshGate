# center-deployer (ADR-012): docker CLI + compose плъгин + python3 (само stdlib).
# docker:<версия>-cli носи compose плъгина; python3 е пакет на Alpine, не Python зависимост.
FROM docker:27.5.1-cli
RUN apk add --no-cache python3
COPY deployer.py /opt/center/deployer.py
# без отворени портове; само изходящи заявки към api:8000
ENTRYPOINT ["python3", "-u", "/opt/center/deployer.py"]
