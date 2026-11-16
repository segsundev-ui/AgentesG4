"""Salva Client ID/Secret por entrada oculta em cofre DPAPI próprio; sem rede."""
import argparse,getpass,sys

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('service',choices=['mercado-livre','olist-v3'])
    a=p.parse_args()
    if sys.platform!='win32':raise SystemExit('Este cofre é Windows DPAPI. Configure outro cofre no ambiente alvo.')
    if a.service=='mercado-livre':import ml_oauth_local as vault
    else:import olist_v3_oauth_local as vault
    client_id=getpass.getpass('Client ID (entrada oculta): ').strip()
    secret=getpass.getpass('Client Secret (entrada oculta): ').strip()
    if not client_id or not secret:raise SystemExit('Campos obrigatórios. Nada foi salvo.')
    vault.save('app',{'client_id':client_id,'client_secret':secret})
    print('Aplicativo salvo no cofre protegido. Conclua OAuth e confira a conta antes de operar.')

if __name__=='__main__':main()
