import schedule
import time
import subprocess
import sys
import os
import json

# Define a pasta base uma única vez
PASTA_ATUAL = os.path.dirname(os.path.abspath(__file__))

def carregar_config():
    config_path = os.path.join(PASTA_ATUAL, "markets_NO.json")
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"Erro ao carregar markets_NO.json no scheduler: {e}")
        return None

def executar_bot(nome_script, location_name=None):
    """Função genérica para executar qualquer bot."""
    target_msg = f" para {location_name}" if location_name else ""
    print(f"Executando Bot {nome_script}{target_msg}...")
    caminho_completo = os.path.join(PASTA_ATUAL, nome_script)
    try:
        cmd = [sys.executable, caminho_completo]
        if location_name:
            cmd.append(location_name)
        subprocess.run(cmd, check=True)
    except subprocess.CalledProcessError as e:
        print(f"Erro ao executar {nome_script}: {e}")

# Definir os horários usando as configurações do JSON
config = carregar_config()
if config:
    print("Carregando horários do markets_NO.json:")
    for loc in config.get("locations", []):
        name = loc.get("name")
        exec_time = loc.get("execution_time")
        enabled = loc.get("enabled", True)
        
        if enabled and exec_time:
            print(f" - Agendando {name} para as {exec_time}")
            schedule.every().day.at(exec_time).do(executar_bot, "bot_temperatura_NO_Kelly.py", name)
else:
    print("Aviso: Falha ao carregar configurações. Usando horário padrão.")
    schedule.every().day.at("22:00").do(executar_bot, "bot_temperatura_NO_Kelly.py")


print("Scheduler iniciado com sucesso!")

def start_scheduler():
    """Loop principal do agendador. Pode ser executado em thread separada."""
    print("Scheduler thread iniciada.")
    while True:
        schedule.run_pending()
        time.sleep(10) # Dorme 10 segundos para reagir rápido a novos horários

if __name__ == "__main__":
    start_scheduler()