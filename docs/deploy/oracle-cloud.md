# Securo na Oracle Cloud (Always Free)

Este guia coloca o Securo deste fork numa VM gratuita da Oracle Cloud, com HTTPS, nome e logo próprios e backup diário. No fim você terá:

- o app em `https://seu-dominio`, acessível de qualquer lugar;
- o código **deste fork** compilado na própria VM (as imagens publicadas pelo upstream não têm as funcionalidades nem as migrations do fork);
- backup diário do banco e dos anexos, que você pode baixar para o seu computador.

Arquivos usados: [`deploy/oracle/compose.vm.yml`](../../deploy/oracle/compose.vm.yml), [`deploy/oracle/Caddyfile`](../../deploy/oracle/Caddyfile) e [`deploy/oracle/backup.sh`](../../deploy/oracle/backup.sh).

---

## 1. Custos: o que é gratuito

A página da Oracle mistura duas ofertas:

| | Trial (US$300) | Always Free |
|---|---|---|
| Duração | 30 dias | Sem prazo |
| Depois do prazo | O que não é Always Free é parado ou apagado | Continua funcionando |

Use **só recursos marcados como "Always Free-eligible"** no console. Este guia usa:

- uma VM **Ampere A1 (Arm)**: escolha a quantidade de OCPUs e memória que o console marcar como Always Free;
- o disco de boot da VM (o Always Free inclui block storage; 50–100 GB sobram);
- Caddy e Let's Encrypt para HTTPS, gratuitos;
- um subdomínio gratuito (DuckDNS) ou um domínio próprio.

**A VM AMD de 1 GB não serve**: Postgres, Redis, backend e worker não cabem nela.

**Recuperação de VM ociosa.** Em contas só Free Tier, a Oracle pode recuperar uma VM Always Free cujo uso de CPU, rede e memória fique muito baixo por 7 dias. Um app pessoal fica ocioso quase o tempo todo. Duas saídas:

- **Converter a conta para Pay As You Go** e criar um alerta de orçamento (Billing → Budgets) de R$1. Continua custando zero enquanto você ficar dentro dos limites gratuitos, e a VM deixa de ser recuperada por ociosidade.
- Ficar no Free Tier puro e contar com o backup diário (seção 9) para recriar a VM se ela for recuperada.

As regras mudam de tempos em tempos: confira a FAQ do Free Tier ("idle compute instances") antes de decidir.

---

## 2. Criar a VM

1. Console → **Compute → Instances → Create instance**.
2. **Image**: Canonical Ubuntu 24.04 (a variante aarch64 aparece ao escolher o shape Arm).
3. **Shape**: Ampere → `VM.Standard.A1.Flex`, com OCPUs e memória dentro do Always Free.
   Se aparecer **"Out of host capacity"**, tente outro *availability domain* ou outro horário; é comum em regiões concorridas.
4. **Networking**: crie uma VCN nova com sub-rede pública e marque **Assign a public IPv4 address**.
5. **SSH keys**: envie a sua chave pública (ou baixe a gerada e guarde em local seguro).
6. **Boot volume**: 100 GB.
7. Crie e anote o **IP público**.

Para entrar: `ssh ubuntu@SEU_IP`.

---

## 3. Liberar as portas 80 e 443

São **duas camadas**, e as duas precisam ser abertas.

**3.1 Na Oracle (Security List da VCN).** Console → Networking → Virtual Cloud Networks → sua VCN → Security Lists → Default → **Add Ingress Rules**:

| Source CIDR | Protocol | Destination port |
|---|---|---|
| `0.0.0.0/0` | TCP | 80 |
| `0.0.0.0/0` | TCP | 443 |
| `0.0.0.0/0` | UDP | 443 |

Deixe **Source Port Range** vazio (aparece como **All**). É a porta de saída de quem acessa, que é aleatória: com 80 ou 443 ali, ninguém consegue entrar.

**3.2 Na VM (iptables).** As imagens Ubuntu da Oracle trazem regras próprias que bloqueiam tudo além do SSH, mesmo com a Security List aberta:

```bash
sudo iptables -I INPUT 5 -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 5 -m state --state NEW -p tcp --dport 443 -j ACCEPT
sudo iptables -I INPUT 5 -m state --state NEW -p udp --dport 443 -j ACCEPT
sudo netfilter-persistent save
```

O `5` é a posição da regra `REJECT` nessas imagens: as novas precisam ficar **antes** dela. Confira com `sudo iptables -L INPUT --line-numbers -n` e, se o `REJECT` estiver em outra linha, use o número dela.

**Nunca abra** 3000, 8000 (backend), 5432 (Postgres) ou 6379 (Redis). Tudo passa pelo Caddy.

---

## 4. Domínio

O HTTPS e os passkeys precisam de um domínio; não funcionam num IP.

- **Gratuito**: crie um subdomínio em duckdns.org (por exemplo `minhascontas.duckdns.org`) apontando para o IP público da VM.
- **Próprio**: crie um registro `A` apontando para o IP público.

Confira antes de seguir: `ping seu-dominio` deve responder com o IP da VM.

---

## 5. Instalar Docker e baixar o fork

```bash
sudo apt-get update && sudo apt-get -y upgrade
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker ubuntu
exit   # saia e entre de novo pelo ssh para o grupo docker valer

git clone https://github.com/danillopneto/securo.git ~/securo
cd ~/securo
```

---

## 6. Configurar o `.env`

```bash
cp .env.example .env
nano .env
```

O mínimo:

```bash
# Domínio que aponta para a VM (seção 4). O Caddy pede o certificado para ele.
DOMAIN=minhascontas.duckdns.org
FRONTEND_URL=https://minhascontas.duckdns.org

# Senha do banco: gere com `openssl rand -hex 24`.
POSTGRES_PASSWORD=...

# SECRET_KEY: veja a seção 8 se for trazer dados do seu computador.
SECRET_KEY=

# Nome e logo da instância (opcional).
APP_NAME=Finanças da Família
APP_LOGO_PATH=/branding/logo.png

# Idioma da tela de login para quem ainda não escolheu um (padrão: inglês).
APP_LANGUAGE=pt-BR
```

**Nome e logo.** Coloque a imagem em `~/securo/branding/logo.png` (PNG, JPEG, WebP ou GIF; SVG não é aceito). Quadrada e com 512×512 ou mais fica melhor. Sem `APP_NAME` e `APP_LOGO_PATH`, o app continua como Securo.

Se usar sincronização com o Pluggy, cadastre `https://seu-dominio/oauth/callback` como redirect URI no painel do Pluggy.

---

## 7. Subir

```bash
cd ~/securo
docker compose -f docker-compose.prod.yml -f deploy/oracle/compose.vm.yml up -d --build
```

O primeiro build leva alguns minutos (as imagens são compiladas na VM, para Arm). Acompanhe com:

```bash
docker compose -f docker-compose.prod.yml -f deploy/oracle/compose.vm.yml ps
docker compose -f docker-compose.prod.yml -f deploy/oracle/compose.vm.yml logs -f caddy backend
```

Abra `https://seu-dominio`. Numa instalação nova, a primeira tela cria o administrador.

Para não repetir os dois `-f`, crie um atalho:

```bash
echo "alias dc='docker compose -f docker-compose.prod.yml -f deploy/oracle/compose.vm.yml'" >> ~/.bashrc
source ~/.bashrc
```

Os comandos abaixo usam `dc`.

---

## 8. Trazer os dados do seu computador

Faça isso **antes** de usar a VM para lançar qualquer coisa: o restore substitui o banco.

**O que precisa ir junto:**

| O quê | Por quê |
|---|---|
| Banco (`pg_dump`) | Todos os dados financeiros |
| Anexos (volume `attachments`) | Comprovantes e logos ficam fora do banco |
| `SECRET_KEY` | Cifra as credenciais salvas (Pluggy, 2FA, plugins) |

**`SECRET_KEY`:** se o `.env` do seu computador **não** tem `SECRET_KEY`, a chave foi gerada e guardada no banco, e vai junto no dump: deixe vazio na VM também. Se tem, copie **exatamente o mesmo valor** para o `.env` da VM. Com outra chave, conexões bancárias e 2FA deixam de abrir.

**8.1 No seu computador** (PowerShell, na pasta do repositório, com o stack local rodando):

```powershell
docker compose exec db pg_dump -U postgres -Fc -f /tmp/securo.dump securo
docker compose cp db:/tmp/securo.dump .\securo.dump
docker run --rm -v securo_attachments:/data -v ${PWD}:/out alpine tar czf /out/attachments.tgz -C /data .
scp .\securo.dump .\attachments.tgz ubuntu@SEU_IP:~/
```

O dump é gerado dentro do container e copiado depois porque o redirecionamento `>` do PowerShell pode corromper arquivos binários. Se o nome do volume for outro, veja com `docker volume ls | findstr attachments`.

**8.2 Na VM:**

```bash
cd ~/securo
dc stop backend celery-worker celery-beat frontend caddy
dc cp ~/securo.dump db:/tmp/securo.dump
dc exec db pg_restore -U postgres -d securo --clean --if-exists --no-owner /tmp/securo.dump
dc exec db rm /tmp/securo.dump
dc run --rm --no-deps -v ~/:/in --entrypoint sh backend -c "tar xzf /in/attachments.tgz -C /app/data/attachments"
dc up -d
rm ~/securo.dump ~/attachments.tgz
```

O serviço `migrate` roda sozinho no `up` e aplica as migrations que faltarem. Por isso a VM precisa estar na mesma versão do fork que o seu computador, ou numa mais nova.

**8.3 Confira** saldos, alguns anexos e uma conexão bancária. Só então desligue o stack local, e **não use os dois ao mesmo tempo**: os bancos não sincronizam.

**Passkeys** cadastrados em `localhost` não valem no domínio novo: cadastre de novo. Senha e 2FA continuam funcionando.

---

## 9. Backup diário

```bash
crontab -e
```

Adicione:

```
30 3 * * * cd /home/ubuntu/securo && ./deploy/oracle/backup.sh >> /home/ubuntu/securo-backups/backup.log 2>&1
```

Todo dia às 03:30 (UTC), o script grava em `~/securo-backups/` um dump do banco e um arquivo dos anexos, e mantém só os 2 últimos de cada (`KEEP_LAST` muda isso). Teste uma vez à mão: `./deploy/oracle/backup.sh`.

**Baixar para o seu computador** (PowerShell):

```powershell
scp "ubuntu@SEU_IP:~/securo-backups/securo-*.dump" .\backups\
scp "ubuntu@SEU_IP:~/securo-backups/attachments-*.tgz" .\backups\
```

**Restaurar** um backup (na VM ou no seu computador) é o mesmo processo da seção 8, com os arquivos do backup.

Uma cópia **fora da VM** é o que protege de verdade: se a VM for perdida, os backups dentro dela vão junto. Baixe com regularidade, ou envie para o Object Storage da Oracle (tem cota gratuita). Esses arquivos contêm todos os seus dados financeiros: guarde-os onde guardaria os próprios dados.

**Teste a restauração** pelo menos uma vez, por exemplo no seu computador.

---

## 10. Atualizar

```bash
cd ~/securo
./deploy/oracle/backup.sh     # backup antes de atualizar
git pull
dc up -d --build
docker image prune -f         # remove imagens antigas
```

---

## 11. Trocar nome ou logo

- **Só trocar a imagem**: substitua `~/securo/branding/logo.png`. Vale no próximo carregamento da página, sem reiniciar.
- **Mudar `APP_NAME`, `APP_LOGO_PATH` ou `APP_LANGUAGE`**: edite o `.env` e rode `dc up -d`. Use `up -d`, não `restart`: o `restart` não relê o `.env`.

Quem instalou o app (PWA) pode continuar vendo o ícone antigo até reinstalar; é cache do sistema operacional.

---

## 12. Usar no Claude (MCP)

Com os agentes ligados (`AGENTS_ENABLED=true` e `COMPOSE_PROFILES=agents`), um app de IA de fora pode consultar a instância pelo servidor MCP do Securo. Por padrão ele só responde dentro da VM. Para publicá-lo, adicione ao `.env` e rode `dc up -d --build`:

```bash
AGENTS_EXTERNAL_MCP_URL=https://seu-dominio/mcp
```

O Caddy passa a atender só o caminho `/mcp`; a porta 8765 continua fechada. Toda chamada precisa de um token.

1. No app, abra **Agentes > Provedores de IA > Acesso MCP externo** e clique em **Gerar token**. Com **Permitir alterações** desligado, o token só consulta.
2. No Claude, pelo navegador, adicione um conector personalizado com o endereço acima e o cabeçalho `authorization` com o valor `Bearer SEU_TOKEN`.
3. Pergunte algo como "quanto gastei com mercado este mês?".

**Antes de conectar:**

- Quem tiver o token lê todas as finanças do espaço por 90 dias (`AGENTS_MCP_EXTERNAL_TTL_DAYS` muda o prazo). Não o coloque no endereço nem numa conversa.
- Num plano Team ou Enterprise, o conector é da organização e o cabeçalho é o mesmo para todos: quem puder usá-lo lê as suas finanças. Prefira o Claude Code, que guarda o token só no seu computador:

  ```bash
  claude mcp add --scope user --transport http meu-securo https://seu-dominio/mcp --header "Authorization: Bearer SEU_TOKEN"
  ```

- Para cancelar os tokens, gere outro `AGENTS_MCP_JWT_SECRET` (`openssl rand -hex 32`) no `.env` e rode `dc up -d`. Isso cancela todos de uma vez.
- Para fechar o acesso, apague `AGENTS_EXTERNAL_MCP_URL` e rode `dc up -d`.

---

## 13. Preços dos supermercados (opcional)

Com `SUPERMARKET_PRICES_ENABLED=true`, a coleta diária lê as ofertas do Cerrado. Costa, Dia a Dia e Tatico publicam encartes em imagem, lidos por OCR (sem IA) num contêiner à parte, sem internet nem segredos. Para incluí-los, ajuste o `.env`:

```bash
COMPOSE_PROFILES=agents,flyers
SUPERMARKET_OCR_URL=http://flyer-ocr:8091
```

Depois rode `dc build flyer-ocr` e `dc up -d`. A imagem ocupa cerca de 1 GB de disco e a leitura usa até 750 MB de memória. O primeiro dia leva cerca de 40 minutos; os seguintes, cerca de 10.

---

## 14. Problemas comuns

| Sintoma | Causa provável |
|---|---|
| O site não abre e o Caddy não emite o certificado | Portas 80/443 fechadas: confira as **duas** camadas da seção 3 e o DNS da seção 4 |
| "Out of host capacity" ao criar a VM | Falta de capacidade na região: tente outro availability domain ou outro horário |
| O build falha por falta de memória | Rode `dc build` de novo; se persistir, aumente a memória da VM dentro do Always Free |
| Conexões bancárias ou 2FA não abrem depois da migração | `SECRET_KEY` diferente do original (seção 8) |
| Anexos aparecem quebrados | Volume de anexos não restaurado (seção 8.2) |
| A logo não aparece | Arquivo fora de `~/securo/branding`, formato não aceito (SVG) ou maior que 5 MB: veja `dc logs backend \| grep APP_LOGO_PATH` |
