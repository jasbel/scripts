# scripts / xtool

Arsenal de herramientas globales expuesto como comando `xtool`
(alias corto: `x` — ambos apuntan al mismo CLI, p.ej. `x info` equivale a `xtool info`).
Cada herramienta es un módulo en `xtool/tools/` y se invoca como `xtool <comando>`.

## Instalar el comando `xtool`

Requisito: [uv](https://docs.astral.sh/uv/). Si no está:

```bash
# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh
```

```powershell
# Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Desde la raíz del proyecto (`.../scripts`):

```bash
uv tool install --editable .
```

Esto crea un entorno aislado y deja el ejecutable en `~/.local/bin/xtool`.
Con `--editable` los cambios y las nuevas herramientas que agregues a `xtool/tools/`
se reflejan sin reinstalar.

Verifica con `xtool info`: si `~/.local/bin` falta en el PATH, muestra el
comando exacto para tu OS (zsh, bash o `setx` en Windows).

Comprobar instalación:

```bash
xtool                 # lista los comandos disponibles
xtool kill-port 3000  # ejemplo de uso
x kill-port 3000      # alias corto de xtool
```

> El alias `x` se define en `[project.scripts]` de `pyproject.toml`; una
> instalación (`uv tool install --editable .`) crea `x` y `xtool` juntos.
> Ojo: al agregar o cambiar entry points, un `uv tool upgrade` no basta (no
> crea los symlinks nuevos) — `xtool update` lo detecta tras el pull y
> reinstala solo; a mano: `uv tool install --editable . --force`.

## Plataformas (macOS, Linux, Windows)

El arsenal funciona en los tres OS; particularidades por comando:

- **Núcleo y git-\*** (CLI, `update`, `info`, `git-diff`, `git-cherry`,
  `git-deploy`, `git-pick`, `git-separe`): portables. En Windows los ejecutables son
  `x.exe` / `xtool.exe`.
- **kill-port**: usa `lsof` si existe, luego contenedores Docker y por último
  psutil — el fallback lo hace funcionar en los tres OS.
- **emails**: requiere node/npm en el PATH (en cualquier OS). En Windows,
  `SOLOCRUCEROS_TEMPLATES_DIR` debe apuntar al repo Symfony en el `.env`
  (el default es una ruta de Linux).
- **run-css**: el directorio base de los sitios es una ruta de Linux; en
  macOS/Windows define `SOLOCRUCEROS_SITES_DIR` en el `.env` apuntando al
  directorio que contiene `solocruceros.com/` y `solocruceros_latam/`.
- **pdf2doc**: requiere `uv` en el PATH (solo la primera vez, para
  auto-instalar pdf2docx); luego el binario se resuelve solo también en
  `~/.local/bin`. Portable en los tres OS.
- **npm multiplataforma**: npm se invoca por ruta absoluta (`npm_argv` en
  `xtool/common/utils_command.py`) porque en Windows npm es un `.cmd` que
  `subprocess` no resuelve por nombre corto.
- **Completado zsh**: solo macOS/Linux (Windows usa PowerShell/WSL).

## Ayuda de un comando

Cada comando documenta sus argumentos y opciones en la terminal, sin abrir
el README y desde cualquier directorio:

```bash
xtool help git-deploy   # manual completo del comando
xtool git-deploy -h     # equivalente: -h/--help justo tras el comando
```

El manual sale del docstring del módulo del tool (`xtool/tools/<name>.py`),
así que todo comando nuevo ya trae ayuda sin configurar nada.

### Atajos de los comandos `git-*`

Los comandos `git-*` también se pueden llamar sin el prefijo `git-`:

```bash
xtool diff            # = xtool git-diff
xtool cherry          # = xtool git-cherry
xtool cherry-origin   # = xtool git-cherry-origin
xtool deploy          # = xtool git-deploy
xtool pick            # = xtool git-pick
xtool replicate       # = xtool git-replicate
xtool separe          # = xtool git-separe
```

Si existe un tool propio con el nombre corto, ese tiene prioridad sobre el atajo.

## Emails

`xtool emails` maneja el proyecto de preview de emails que vive en `xtool/emails/`
(server Express con hot-reload para las plantillas de solocruceros y odoo).
Requiere node/npm en el PATH; la primera vez instala las dependencias solo.

```bash
xtool emails                # server de preview con hot-reload (default, puerto 3466)
xtool emails --port 3500    # server en otro puerto
xtool emails build          # compila MJML -> HTML una sola vez
xtool emails watch          # compila MJML y recompila al guardar
xtool emails extract        # extrae datos del HTML de referencia a data.json
```

Configuración del proyecto (rutas de templates, SMTP para envíos de prueba)
en `xtool/emails/.env` — ver `xtool/emails/.env.example`.

## titles

`xtool titles` recupera el `<title>` de una lista de páginas (en paralelo) y
detecta cambios entre corridas. Sustituye a `scripts/get-titles.sh`.

```bash
# rutas por parámetro (base_url + rutas; "Nombre|/ruta" para fijar el nombre)
xtool titles https://www.solocruceros.com /minicruceros /cruceros-desde-malaga

# lista custom de URLs completas (pueden ser de dominios distintos)
xtool titles --pages https://dominio.com/pag1 https://dominio.com/pag2
xtool titles -p "Home|https://dominio.com/" https://otro.com/x --track

# listas guardadas en YAML (~/.config/xtool/titles.yaml)
xtool titles --init                  # crea el YAML de ejemplo
xtool titles --list                  # sets configurados
xtool titles --set ig                # revisa el set 'ig'
xtool titles --set ig https://sbox-mediterraneo.solocruceros.com  # otra base_url

# verificar cambios
xtool titles --set desde --track     # compara con la corrida anterior y la guarda
xtool titles --set ig -o titles.json # guarda JSON
xtool titles --set ig --compare titles.json
```

Formato del YAML (ruta alternativa con `-c` o `XTOOL_TITLES_CONFIG`):

```yaml
default: desde
sets:
  desde:
    base_url: https://www.solocruceros.com
    rutas:
      - /minicruceros
      - Málaga|/cruceros-desde-malaga
      - {name: Miami, path: /cruceros-desde-miami}
```

Con `--track`/`--compare` sale con código 1 si algún título cambió. Las
referencias de `--track` se guardan en `~/.local/state/xtool/titles/`.

## git-diff

`xtool git-diff` genera un mensaje de commit Conventional Commits con la
cabecera en inglés (`<tipo>(<ámbito>): <descripción>`) y las descripciones
en español (bullets `* ` en voz pasiva) a partir del diff staged, usando IA
(zai-sdk, modelo `glm-5.3-flash`).

```bash
git add ...            # staging de los cambios a commitear
xtool git-diff         # analiza el diff y genera el mensaje
xtool git-diff --commit <id>   # descripción alternativa de un commit existente
xtool git-diff --commit-push   # genera el mensaje, commitea el staged y pushea
xtool git-diff -y              # forma corta de --commit-push
xtool git-diff -a              # incluye json, yaml, .gitignore y test.py (--include-excluded)
```

- Sigue la convención del equipo: tipos
  `feat|fix|security|refactor|perf|test|docs|build|ci|chore|style`,
  descripción en imperativo, en minúscula, sin punto final y cabecera de
  menos de 72 caracteres. De la tercera línea al final, bullets en español.
  `--with-types` queda obsoleto (el ámbito ya va en la cabecera).
- Valida la rama actual contra `<tipo>/issue-<id>/<descripcion-corta>`
  (tipos `feature|fix|hotfix|refactor|security|docs|test|chore`): si no
  cumple, es genérica o es protegida (`production`) avisa y propone un
  nombre con el `git branch -m` / `git switch -c` a ejecutar. Las ramas
  principales (`main`, `master`, `pre`) no se validan. Es solo un aviso: no
  bloquea `-y`.
- Con `--commit <id>` se analiza el diff de ese commit (`git show`, admite
  hash, `HEAD~1`, rama, ...) en lugar del diff staged y se genera una
  descripción alternativa de sus cambios.
- Con `--commit-push` (o su forma corta `-y`) el mensaje generado se usa
  directamente: commitea el
  diff staged, hace `git pull --no-rebase --no-edit` para integrar el
  trabajo remoto y, si el merge sale limpio, pushea (a su upstream, o
  `git push -u origin <rama>` si la rama aún no lo tiene). El pull va tras
  el commit porque git se niega a mergear con cambios staged. Solo si el
  pull termina en conflicto NO se pushea: el commit queda en local y el
  conflicto se resuelve a mano. Incompatible con `--commit <id>`.
- Por defecto se excluyen `*.json`, `*.yaml`/`*.yml`, `.gitignore` y
  `test.py`; con `--include-excluded` (o `-a`) se analizan también. Se
  combina con `-y`: `xtool git-diff -a -y`.
- Requiere `TOKEN_AI` en el `.env` del proyecto o en el del arsenal.
- El commit ganador se copia al portapapeles (listo para `git commit`);
  con `--commit-push` no se copia: el commit ya lo hace el propio comando.
- Si la rama lleva el ID de la tarea (`fix/issue-45315/...`, o ramas viejas
  como `feat-123`, `issue/45`, `hotfix-789`, `feature/login-45315`), el
  ID se añade a la cabecera entre corchetes tras los dos puntos
  (`fix(newsletter): [45315] validate subscription requests`, contando para
  el límite de 72 caracteres), el commit termina con
  `Refs: #45315` y se sugiere el título del MR
  (`[FIX] #45315 - Validate newsletter subscription requests`).
- El diff se limita a 1M de caracteres: se excluyen lockfiles, binarios y
  generados y, si aún supera el límite, se trunca por archivo dejando un
  resumen (`--compact-summary`) de lo omitido.

## gen-video

`xtool gen-video "prompt"` genera videos con IA (CogVideoX de Z.ai vía
zai-sdk, con `TOKEN_AI`): crea la tarea asíncrona, muestra los cambios de
estado y al terminar imprime las URLs y descarga el mp4 en `~/Downloads`.

```bash
xtool gen-video "un gato astronauta flotando en el espacio"
xtool gen-video "prompt..." --quality speed --size 1280x720   # genera más rápido (mismo precio)
xtool gen-video "prompt..." --duration 5                      # 5s en vez de 10s
xtool gen-video --image foto.png "anima esta foto"            # imagen -> video
xtool gen-video --image a.png --image b.png "transición"      # primera/última frame
xtool gen-video "prompt..." --out clip.mp4                    # otra ruta de descarga
xtool gen-video "prompt..." --no-download                     # solo URLs
xtool gen-video "prompt..." --no-wait                         # crea la tarea y sale
xtool gen-video --task <id>                                   # retoma una tarea previa
```

- Por defecto **maximiza la tarifa plana** ($0.2/video iguales): 10s, 60fps,
  `quality` y 4K (3840x2160). Como 4K/quality tarda más en generarse, el
  `--timeout` por defecto es 1800s.
- Opciones: `--model` (default `cogvideox-3`), `--quality speed|quality`,
  `--size` (720p a 4K, lista fija), `--fps 30|60`, `--duration 5|10`,
  `--no-audio` para desactivar el audio generado por IA, `--dry-run` para
  ver la petición sin llamar a la API (no cobra).
- Imágenes: `--image` repetible (o separada por comas), URL o ruta local
  (png/jpg ≤5M, va en base64). Con 2 imágenes es modo **primera y última
  frame**, que la API solo permite en `speed` (el comando lo cambia solo
  con aviso). Prompt máx 512 caracteres.
- Con `--no-wait` se imprime el ID de la tarea para retomarla después con
  `--task <id>` (útil también tras un `--timeout`).
- Requiere `TOKEN_AI` en el `.env` del proyecto o en el del arsenal.

## run-css

`xtool run-css` ejecuta `npm run css` (compilación SASS vía gulp) en todos los
directorios `symfony_*` de solocruceros, del origen elegido:

- `es` (default): `sites/solocruceros.com/DDD/1_Presentation/Web`
- `la`: `sites/solocruceros_latam/solocruceros.com/DDD/1_Presentation/Web`

```bash
xtool run-css                        # origen es
xtool run-css --origin la            # origen la (satélite latam)
xtool run-css --base <otro/dir>      # otro directorio base arbitrario
```

- Al terminar muestra un resumen con los directorios donde el comando no se
  pudo ejecutar (sin `package.json`/script `css` o con error de npm).
- Devuelve código de salida 1 si alguno no se ejecutó — útil para scripts.

## git-cherry

`xtool git-cherry [ruta_repo_origen] [hash_commit]` transporta un commit de otro
repositorio local al repo del directorio actual, dejando los cambios en staging
sin commitear (revisa con `git diff --cached`).

Ambos argumentos son opcionales:

- **ruta_repo_origen**: si no se envía, se toma del origen por defecto, con
  esta prioridad: override temporal de `git-cherry-origin` (vigente) >
  variable `GIT_CHERRY_ORIGEN` (entorno o `.env`, ej. el `.env` del arsenal
  con la ruta del monorepo de origen). Puede ser cualquier subdirectorio del
  repo origen.
- **hash_commit**: si no se envía: `stash@{0}` del origen → cambios sin
  commitear del origen (commit temporal con `git stash create`, sin tocar el
  repo) → error "no hay información de cambios". Los untracked de un
  `stash -u` también se transportan.

El repo destino debe estar limpio (`git status` limpio, untracked incluido;
el chequeo es sobre toda la raíz del repo destino). Si está sucio, el error
lista las entradas exactas que ve git; con `-f`/`--force` se continúa de
todos modos.

### Origen temporal (git-cherry-origin)

`xtool git-cherry-origin` cambia el origen por defecto de `git-cherry` por un
tiempo limitado, sin tocar `GIT_CHERRY_ORIGEN`:

```bash
xtool git-cherry-origin /ruta/.../Web/symfony_colombia        # activa 30 min
xtool git-cherry-origin /ruta/.../Web/symfony_mexico --min 60 # otra duración
xtool git-cherry-origin --current                             # origen = directorio actual
xtool git-cherry-origin                                       # estado y minutos restantes
xtool git-cherry-origin --reset                               # cancela ya
```

- `--current` toma como origen el directorio desde donde se ejecuta el comando
  (debe estar dentro de un repo git); combina con `--min`. En ambos casos se
  guarda la rama actual del repo origen como referencia informativa
  (`git-cherry` transporta `stash@{0}` o los cambios sin commitear, sin
  importar la rama).

- El vencimiento es **perezoso**: no hay proceso de fondo; al expirar,
  `git-cherry` vuelve solo al valor de `GIT_CHERRY_ORIGEN` (aunque la máquina
  se haya reiniciado entremedias). Mientras está vigente, `git-cherry` avisa
  en cada corrida cuánto falta.
- El override es **global**: afecta a `git-cherry` desde cualquier directorio.
  Prioridad: ruta como argumento > override temporal > `GIT_CHERRY_ORIGEN`.

### Modo acotado (origen = subdirectorio)

Si la ruta del origen es un subdirectorio del repo origen (p.ej.
`.../Web/symfony_home`), solo se transportan los cambios bajo ese
subdirectorio y se mapean de forma determinista al subdirectorio del repo
destino donde se ejecuta el comando (p.ej. `.../Web/symfony_chile`):

```
<origen_sub>/ruta/archivo  ->  <destino_sub>/ruta/archivo
```

Se aplica archivo por archivo con `git apply -3` (sin detección de renombres),
así que en un monorepo con varias apps parecidas git no puede "adivinar" y
esparcir cambios en apps no deseadas. Si un diff no aplica limpio: archivo
inexistente en destino → se agrega completo; conflicto → queda como merge
conflict real (unmerged: `git status` lo muestra y se lista con
`git diff --name-only --diff-filter=U`; resuelve editando + `git add`, o
`git checkout --ours/--theirs`); si no, la versión del origen queda como
`<ruta>.desde_origen`.

### Modo repo completo (origen = raíz del repo)

Hace un fetch mínimo por SHA con un remote temporal que remueve al terminar,
cherry-pick `-n -Xno-renames` (sin renombres: nada se reubica por similitud) y
resuelve los conflictos modify/delete cross-repo mapeando la ruta al sufijo que
exista en el destino.

## git-deploy

`xtool git-deploy [commit_o_rango]` despliega commits del repo actual a los
clones de preproducción (sc_clone / sc_clone_2): cherry-pick acotado al
subdirectorio, commit con prefijo `[pre] ` y push. Es el flujo "ir a sc_clone,
buscar el commit, cherry-pick, push" reducido a un solo comando ejecutado
desde donde trabajaste.

```bash
cd ~/projects/symfony-sites/sites/solocruceros.com/DDD/1_Presentation/Web/symfony_home
git add ... && git commit -m "..."
xtool git-deploy              # HEAD -> sc_clone, commitea "[pre] ..." y pushea
xtool git-deploy abc1234      # un commit específico
xtool git-deploy HEAD~2..HEAD # rango: se aplasta (squash) en UN commit por destino
xtool git-deploy -y           # sin pedir confirmación con Enter
xtool git-deploy --no-push    # aplica y commitea, sin pushear
```

- Un commit que toca varios subdirectorios mapeados (p.ej. `symfony_home` y
  `symfony_lujo`) se despliega a **todos** sus destinos en secuencia; los
  archivos fuera de los mapeos se ignoran (se informa el total).
- Resumen + Enter antes de actuar (Ctrl+C cancela). Validaciones: destino
  limpio (si está sucio se excluye, salvo `-f`/`--force`); la rama activa se
  compara con la esperada del mapeo y **solo avisa** si difiere.
- Antes de pushear se actualiza el destino con `git pull --rebase --autostash
  <remote> <rama>` (se omite si la rama aún no existe en el remote). Si el
  rebase conflictúa se aborta y el destino queda SIN PUSH, con el commit
  local intacto para resolver a mano.
- El push es `git push <remote del mapeo> <rama activa del destino>`; no hace
  falta pushear el origen antes: los blobs se leen del repo local.
- Mensaje: `[pre] <subject original>` (con `Origen: <sha>` en el cuerpo y el
  autor original). Los rangos generan un solo commit
  `[pre] <subject más nuevo> (N commits)` con la lista completa.
- Si un destino conflictúa (merge conflicts o `.desde_origen`), queda SIN
  commitear ni pushear (cambios en staging para resolver a mano) y se continúa
  con los demás. Sale con código 1 si algo falló o quedó pendiente.

### scss → css compilado

Si algún archivo transportado de un app es `*.scss`, se ejecuta `npm run css`
en el subdirectorio del **destino** antes de commitear y el css generado entra
en el **mismo commit `[pre]`** (los css compilados están trackeados en estos
repos). Si el app no tiene `package.json` o no define el script `css`: aviso y
se commitea sin compilar. Si `npm run css` falla: ese destino queda PENDIENTE
(sin commit/push).

Los conflictos o `.desde_origen` en `assets/css/base/*.css` se **auto-resuelven
con la versión del origen** (incoming): son artefactos compilados, no código a
conciliar. Si tras resolverlos no queda ningún otro conflicto, el destino se
commitea y pushea normal; si quedan conflictos en otros archivos, el destino
queda PENDIENTE con los css ya resueltos en staging.

### Configuración

`~/.config/xtool/git-deploy.json` (o la ruta de la variable `GIT_DEPLOY_CONFIG`):

```json
{
  "mapeos": [
    {
      "origen": "~/projects/symfony-sites/sites/solocruceros.com/DDD/1_Presentation/Web",
      "destino": "~/projects/symfony-sites/sites/sc_clone/DDD/1_Presentation/Web",
      "patron": "symfony_*",
      "rama": "home-symfony",
      "remote": "origin"
    }
  ]
}
```

- `origen`/`destino`: subdirectorios (admiten `~`); `rama` es la esperada en el
  destino (solo validación con aviso) y `remote` el destino del push (default
  `origin`).
- `patron`: expande el mapeo a los subdirectorios de primer nivel de `origen`
  cuyo nombre matchee el glob — un solo mapeo `Web -> Web` con `symfony_*`
  cubre todos los apps `symfony_*` actuales y futuros, y cada app se despliega
  por separado (su propio commit `[pre]`) solo si el commit lo toca. Un mapeo
  explícito (sin `patron`) con el mismo `origen` gana sobre el patrón.
- La lógica de transporte (modo acotado archivo por archivo con `git apply -3`)
  vive en `xtool/common/git_transport.py`, compartida con `git-cherry`.

## git-replicate

`xtool replicate <alias...> [commit] [--stash] [-y]` replica un commit del
app actual a otros apps `symfony_*` de las raíces principales (europa y
latam). Es el flujo "cherry-origin + cherry uno a uno" reducido a un solo
comando: los cambios quedan **staged sin commitear** en cada destino, con
la misma maquinaria acotada de git-cherry (lectura local de blobs, sin
remotos).

```bash
cd ~/projects/symfony-sites/sites/solocruceros.com/DDD/1_Presentation/Web/symfony_home
xtool replicate cl me             # HEAD -> symfony_chile y symfony_mediterraneo
xtool replicate latam             # HEAD -> mx co cl cr
xtool replicate europa --stash    # cambios sin commitear -> me is lu (home es el origen)
xtool replicate cl me abc1234     # ese commit concreto
xtool replicate all --stash       # cambios sin commitear -> los 8 destinos fijados (y al origen)
xtool replicate cl me -y          # además commitea+pushea cada destino con git-diff -y
```

Aliases de destino: `cl co cr mx home is lu me` (también el nombre
completo, p.ej. `symfony_chile`) y `all` (los destinos fijados menos el
origen). Con la clave `destinos` en la configuración cada alias y `all`
van SIEMPRE a su ruta fijada — nunca a un homónimo del otro árbol.

Grupos por región: `latam` (`mx co cl cr`) y `europa` (`sc me is lu`). El
origen se infiere del directorio actual (el app `symfony_*` que lo
contiene, aunque estés en una subcarpeta) y se omite del grupo sin error:
parado en `symfony_colombia`, `latam` replica a `mx cl cr`; parado en
`symfony_home`, `latam` replica a los 4 y `europa` a `me is lu`. Se pueden
combinar con aliases sueltos (`latam me`) sin duplicar destinos.

- **`--stash`**: replica los cambios sin commitear del origen, untracked
  incluido: crea `git stash push -u`, captura el SHA, lo aplica de vuelta
  al origen (`git stash apply` + drop) y replica ese snapshot — el origen
  nunca pierde sus cambios. Si el worktree está limpio pero existe
  `stash@{0}`, se usa ese (aplicándolo también al origen y conservando la
  entrada).
- **Forzado por defecto**: un destino sucio solo avisa y los conflictos de
  contenido se resuelven con la versión del origen (staged; recuperable de
  HEAD mientras no se commitee). Con `--no-force` el modo es conservador:
  destinos sucios excluidos y conflictos UU para resolver a mano.
- **`-y`**: commitea y pushea cada destino ejecutando `xtool git-diff -y`
  en su repo (mensaje Conventional Commits con IA + commit + pull + push).
  Como toca remotos, pide Enter antes de empezar; `--yes` lo salta.
- Un destino con conflictos o fallos queda reportado (PENDIENTE / FALLO) y
  se continúa con los demás. Exit 1 si algo quedó pendiente.
- Los apps que comparten repo con el origen (p.ej. home → mediterraneo,
  ambos en europa) no interfieren: el apply del stash al origen ocurre
  antes de tocar destinos, y el chequeo de "destino sucio" solo mira el
  subdirectorio del app destino.

Los destinos se buscan como `<raíz>/symfony_<app>` en
`~/.config/xtool/replicate.json` (o la ruta de la variable
`GIT_REPLICATE_CONFIG`) — solo las raíces principales; los clones de
preproducción siguen siendo territorio de `git-deploy`:

```json
{
  "raices": [
    "~/projects/symfony-sites/sites/solocruceros.com/DDD/1_Presentation/Web",
    "~/projects/symfony-sites/sites/solocruceros_latam/solocruceros.com/DDD/1_Presentation/Web"
  ]
}
```

La clave opcional `destinos` fija la ruta exacta de cada app (la clave es
el nombre del app): cada alias va siempre a esa ruta y `all` replica
exactamente esos destinos, menos el origen. Sin ella, `all` barre todos
los `symfony_*` de las raíces y ante ambigüedad (mismo app en europa y
latam) se prefiere el hermano del Web del origen:

```json
{
  "raices": [
    "~/projects/symfony-sites/sites/solocruceros.com/DDD/1_Presentation/Web",
    "~/projects/symfony-sites/sites/solocruceros_latam/solocruceros.com/DDD/1_Presentation/Web"
  ],
  "destinos": {
    "symfony_chile": "~/projects/symfony-sites/sites/solocruceros_latam/solocruceros.com/DDD/1_Presentation/Web/symfony_chile",
    "symfony_colombia": "~/projects/symfony-sites/sites/solocruceros_latam/solocruceros.com/DDD/1_Presentation/Web/symfony_colombia",
    "symfony_costarica": "~/projects/symfony-sites/sites/solocruceros_latam/solocruceros.com/DDD/1_Presentation/Web/symfony_costarica",
    "symfony_mexico": "~/projects/symfony-sites/sites/solocruceros_latam/solocruceros.com/DDD/1_Presentation/Web/symfony_mexico",
    "symfony_home": "~/projects/symfony-sites/sites/solocruceros.com/DDD/1_Presentation/Web/symfony_home",
    "symfony_islasgriegas": "~/projects/symfony-sites/sites/solocruceros.com/DDD/1_Presentation/Web/symfony_islasgriegas",
    "symfony_mediterraneo": "~/projects/symfony-sites/sites/solocruceros.com/DDD/1_Presentation/Web/symfony_mediterraneo",
    "symfony_lujo": "~/projects/symfony-sites/sites/solocruceros.com/DDD/1_Presentation/Web/symfony_lujo"
  }
}
```

## git-pick

`xtool git-pick [--out] <rama_destino> [commit|rango ...]` hace cherry-pick de
commits a otra rama y la pushea **sin salir de la rama actual** (usa un
`git worktree` temporal, tu directorio de trabajo no se toca).

```bash
xtool pick feature/issue-43088/print-web-budget         # HEAD de la rama actual
xtool pick --out feature/issue-43088/print-web-budget   # equivalente
xtool pick feature/x a1b2c3d e4f5g6h                    # varios commits
xtool pick feature/x HEAD~3..HEAD                       # un rango
xtool pick feature/x --no-push                          # aplica sin pushear
xtool pick                                              # destino inferido (último de este repo)
xtool pick -y                                           # acepta el inferido sin preguntar
xtool pick - HEAD~2..HEAD                               # infiere destino + commits explícitos
xtool pick --history                                    # historial de destinos del repo
xtool pick --forget feature/x                           # quita una rama del historial
```

**Destino inferido.** Cada destino usado se guarda por repo (raíz de
`git rev-parse --show-toplevel`) en un SQLite en
`~/.local/state/xtool/xtool.db` (respeta `XDG_STATE_HOME`). Con solo
`xtool pick` se muestra el último destino de ese repo y el historial:
`Enter` lo acepta, un número elige otro del historial, escribir una rama la
usa ahí mismo (y pasa a ser el nuevo último), `q` cancela. Sin historial,
pide la rama. Sin terminal (scripts), requiere `-y` o la rama explícita.

- Origen por defecto: la rama actual y su commit actual (`HEAD`).
- Hace `fetch` de la rama destino; si solo existe en el remoto la crea local
  con tracking. Si el remoto va por delante, fast-forward; si divergieron,
  aborta sin tocar nada.
- Omite los commits que ya están en la rama destino (mismo commit o mismo
  patch-id), así que relanzarlo es seguro.
- Si la rama ya está en checkout en otro worktree, usa ese (debe estar limpio).
- Si hay conflicto, deja el worktree temporal y muestra los pasos para
  resolver, continuar, pushear y eliminar el worktree.
- Opciones: `--no-push`, `-r/--remote <remoto>` (default `origin`), `-x`
  (añade "cherry picked from commit ..." al mensaje), `-y/--yes`,
  `--history`, `--forget <rama>`.

## git-separe

`xtool git-separe` separa los cambios de una rama en **ramas satélite por
servidor web** (slices), para poder fusionar/desplegar/revertir cada
satélite por separado en los monorepos de solocruceros — europa y latam
(el CI despliega por satélite según la ruta que cambia).

```bash
cd ~/projects/symfony-sites/sites/solocruceros.com   # sobre la rama con TODOS los cambios
xtool git-separe            # interactivo: detecta repo, destino (rama actual) y origen
xtool git-separe --repo latam   # fuerza la sección de monorepo de la config
xtool git-separe --dry-run  # solo el plan
xtool git-separe --force    # re-slice: borra las previas (local y remote) y recrea con los cambios nuevos
xtool git-separe --no-push  # crea las slices SIN publicarlas (default: pushea)
xtool git-separe -y         # sin preguntar (falla si no autodetecta el origen)
xtool git-separe --sat ltp=DDD/1_Presentation/Web/latampass   # satélite extra
```

- **repo**: se detecta el monorepo eligiendo la sección de `repos` de la
  config con más satélites localizables en el checkout: la ruta tal cual
  o, si el layout difiere (en latam el sitio cuelga de `solocruceros.com/`
  respecto a la raíz git), buscándola por nombre con `git ls-files`;
  `--repo <id>` la fuerza y `--sat` agrega satélites puntuales.

- **destino**: rama actual por defecto (`--destino` para otra); debe tener
  el patrón `<prefijo-id>/<nombre>` (p.ej. `feat-44913/...`).
- **origen**: autodetección entre las bases del repo (`master`, o `main` si
  no hay `master`) y las ramas con el MISMO prefijo-id (si el destino tiene
  el patrón), excluyendo el destino y slices viejos; prioriza ancestros del
  destino con hint (`origin`/`main`/`master`/`base`) — p.ej. sin más ramas
  `feat-44913/*` el origen será `master` y los slices nacen de él.
- Crea una rama slice por satélite desde el origen aplicando SOLO el diff
  de su ruta (`git diff --binary | git apply --index`). Nombres: con el
  patrón habitual `<prefijo-id>/<nombre>` el alias va tras el id, p.ej.
  `feat-44913/cl/mi-tarea`; sin patrón, `<destino>-sat/<alias>` (no puede
  ser `<destino>/<alias>`: git no admite que coexistan las ramas `X` y
  `X/algo`). Tras commitear **verifica** que el contenido de la ruta en el
  slice sea idéntico al del destino. Al final lista las ramas creadas.
- ¿Cambios nuevos en destino tras dividir? `--force` es el **re-slice**:
  borra las slices previas de ese destino en local, recrea las que tienen
  cambios y las república con `--force-with-lease`; las que quedaron sin
  cambios pendientes se borran también del remote. Solo toca las ramas
  **generadas por el script** (marcador en su commit): ramas ajenas que
  coincidan en nombre no se borran ni sobreescriben.
- Los archivos cambiados fuera de todos los satélites se avisan (no
  entrarían en ningún slice). Por defecto **pushea** las slices creadas al
  remote de la config (default `origin`) tras crearlas; con `--no-push` las
  deja solo locales e imprime el comando (`-p`/`--push` se acepta por
  compatibilidad, ya no hace falta).
- Ejecuta en un **worktree temporal**: tu working tree no se toca y los
  cambios sin commitear se ignoran (los slices capturan solo lo commiteado
  entre origen y destino).
- Tras fusionar TODOS los slices a master, **borra la rama destino**: no la
  fusiones nunca después de sus slices (mismos cambios con commits
  distintos => conflictos duplicados).

### Configuración

`~/.config/xtool/git-separe.json` (o la ruta de la variable
`GIT_SEPARE_CONFIG`); se crea con defaults la primera vez:

```json
{
  "remote": "origin",
  "repos": {
    "europa": {
      "satelites": {
        "me":    "DDD/1_Presentation/Web/symfony_mediterraneo",
        "sc":    "DDD/1_Presentation/Web/symfony_home",
        "islas": "DDD/1_Presentation/Web/symfony_islasgriegas",
        "lujo":  "DDD/1_Presentation/Web/symfony_lujo"
      }
    },
    "latam": {
      "satelites": {
        "cl":    "DDD/1_Presentation/Web/symfony_chile",
        "cr":    "DDD/1_Presentation/Web/symfony_costarica",
        "mx":    "DDD/1_Presentation/Web/symfony_mexico",
        "co":    "DDD/1_Presentation/Web/symfony_colombia"
      }
    }
  }
}
```

- Una sección de `repos` por monorepo; el tool usa la que tenga más rutas
  de satélite presentes en el checkout (`--repo <id>` la fuerza).
- El formato antiguo (`satelites` plano) sigue funcionando como repo único
  (se avisa); la clave ya inexistente `sufijo_slice` se ignora.

## pdf2doc

`xtool pdf2doc` convierte PDF a DOCX manteniendo layout, tablas e imágenes,
con pdf2docx. El DOCX se genera junto al original (mismo nombre, misma
carpeta). Si pdf2docx no está en la máquina, se instala solo con
`uv tool install pdf2docx` la primera vez.

```bash
xtool pdf2doc informe.pdf          # genera informe.docx junto al original
xtool pdf2doc a.pdf b.pdf c.pdf    # varios a la vez
```

- PDFs escaneados (texto en imagen) no se convierten: necesitarían OCR antes.
- Acepta rutas absolutas o relativas desde cualquier directorio; la salida
  siempre queda junto al PDF de origen.

## md-images

`xtool md-images` extrae las imágenes base64 incrustadas en un Markdown
(típico de las exportaciones de Google Docs) a archivos y reemplaza cada
`data:` URI por su ruta relativa. Por defecto van a `<nombre>/img/` junto al
`.md`, que se sobrescribe dejando un respaldo `.md.bak`.

```bash
xtool md-images docs/analisis.md             # → docs/analisis/img/*.png y el .md enlaza ./analisis/img/…
xtool md-images a.md b.md                    # varios a la vez
xtool md-images docs/analisis.md --dry-run   # solo muestra qué haría
xtool md-images doc.md --out assets/img --output doc-limpio.md
```

- Soporta referencias (`[image1]: <data:image/png;base64,…>`) e imágenes en
  línea (`![alt](data:image/png;base64,…)`).
- El nombre del archivo sale del id de la referencia o del alt (slug); si no
  hay, `image<N>`. Los repetidos llevan sufijo `-2`, `-3`…
- `--out <dir>` / `--output <md>`: carpeta de imágenes y Markdown de salida
  (solo con un único archivo); `--no-backup` no crea el `.md.bak`.
- Re-ejecutarlo sobre un `.md` ya limpio no hace nada.

## images

`xtool images` optimiza imágenes (JPG, PNG, WebP, SVG) para web con las
herramientas nativas del sistema (imagemagick, jpegoptim, pngquant, oxipng,
cwebp). Por defecto la original no se modifica: la salida se crea junto a
ella con sufijo `-opt` (`foto.jpg` → `foto-opt.jpg`; con escala
`foto-2x-opt.jpg`; con ancho fijo `foto-800w-opt.jpg`). Con `--replace` se
sobrescribe la original.
Si faltan herramientas, ofrece instalarlas (brew, o `sudo apt` como fallback).

```bash
xtool images foto.jpg assets/ otra.png  # varias rutas (archivos y directorios)
xtool images                            # busca en el directorio actual, lista y confirma
xtool images --2x header.png            # escala 200% (retina) y luego optimiza
xtool images --1.5x --to-webp logo.png  # 150% convertido a WebP
xtool images --dry                      # solo listar qué se haría
xtool images --info logo.svg            # proporción y medidas sugeridas
xtool images -w 512 logo.svg            # SVG → PNG de 512 de ancho (alto proporcional)
xtool images -H 64 --to-webp icono.svg  # 64 de alto, ancho proporcional, en WebP
xtool images --replace assets/          # optimiza en sitio, sin copias -opt
```

- `--2x` / `--1.5x` / `--scale N`: escalar antes de optimizar.
- `-w N` / `-H N`: ancho o alto final en px; la otra medida se calcula
  manteniendo la proporción. Con ambos, encaja dentro de `NxM` sin deformar.
  Funciona con cualquier formato (no se combina con `--scale`).
- **SVG**: se rasteriza a PNG (o WebP con `--to-webp`) al tamaño pedido; sin
  tamaño usa el intrínseco (`width`/`height` o `viewBox`). Requiere
  `rsvg-convert` (brew `librsvg` / apt `librsvg2-bin`; se ofrece instalarlo):
  el renderizador interno de ImageMagick falla con SVG reales. Los SVG con
  `<foreignObject>` (ej. diagramas de Mermaid, textos en HTML) se renderizan
  con Chrome/Chromium headless.
- `--info`: solo muestra dimensiones, proporción, fórmulas (`alto = ancho × k`)
  y, en SVG, medidas sugeridas (1x/1.5x/2x/3x, anchos y altos comunes).
- `-q N`: calidad JPG/WebP (default 82); `--lossless` optimiza sin pérdida.
- `--to-webp`: salida convertida a WebP; `--force` sobrescribe `-opt` existentes;
  `--yes` no pide confirmaciones.
- `--replace`: reemplaza la original por la optimizada. Se genera en un
  temporal y solo al terminar pisa la original (si falla, queda intacta).
  Con `--to-webp` crea `foto.webp` y borra `foto.jpg`. Los SVG se saltan
  (no se sustituye un vector por un raster). Sin redimensionar, si el
  resultado pesa más se conserva la original. Ojo: con `--2x`/`-w` re-ejecutar
  vuelve a escalar.
- Al buscar imágenes se saltan las salidas `*-opt.*` y directorios como
  `node_modules`, `.git`, `vendor` (re-ejecutar en un directorio es seguro).

## images-mojo

**Experimental.** `xtool images-mojo` es una alternativa a `xtool images` para
experimentar con [Mojo](https://mojolang.org): ImageMagick decodifica la imagen
a RGBA crudo de 8 bits, un kernel en Mojo
([`xtool/mojo/images/resize.mojo`](xtool/mojo/images/resize.mojo)) la
redimensiona (Lanczos3 separable, SIMD y multihilo, alfa premultiplicado) y
ImageMagick la vuelve a codificar; terminan los mismos optimizadores que
`images` (jpegoptim, pngquant, oxipng, cwebp).

Instalar Mojo (espacio de usuario, sin sudo; no es dependencia del proyecto):

```bash
uv tool install mojo --with-executables-from mojo-compiler   # deja `mojo` en ~/.local/bin
mojo --version
```

El binario se compila solo en el primer uso (y cuando cambia `resize.mojo`) y
queda cacheado en `~/.cache/xtool/mojo/resize` (o `$XDG_CACHE_HOME`).

```bash
xtool images-mojo --2x header.png              # → header-2x-mojo-opt.png
xtool images-mojo -w 800 --to-webp fotos/      # → *-800w-mojo-opt.webp
xtool images-mojo --bench -w 1000 foto.jpg     # Mojo vs ImageMagick, no escribe nada
xtool images-mojo --bench --2x --reps 10 foto.jpg
```

- Flags: `--2x`, `--1.5x`, `--scale N`, `-w N`, `-H N`, `-q N`, `--to-webp`,
  `--force`, `--dry`, `--yes` (igual que en `images`). Siempre hace falta un
  escalado: sin redimensionar no hay trabajo para Mojo.
- Las salidas llevan `-mojo` antes de `-opt` (`foto-2x-mojo-opt.jpg`), así
  conviven con las de `xtool images` (`foto-2x-opt.jpg`) para compararlas.
- `--bench`: mide el kernel Mojo (solo cómputo y proceso completo) contra
  `magick -filter Lanczos -resize` sobre la misma entrada cruda (mínimo de
  `--reps` repeticiones, default 5) y muestra el PSNR entre ambas salidas.
- El kernel le gana con holgura a `magick -resize` (≈10–20× en cómputo, ≈3×
  contando lanzar el proceso y la E/S), pero el tiempo total del comando lo
  dominan la decodificación/codificación y los optimizadores, así que de punta
  a punta tarda casi lo mismo que `images`.
- Resultado: con el mismo filtro, PSNR ≈ 53 dB contra ImageMagick
  (indistinguible). `images` usa el filtro por defecto de ImageMagick (al
  ampliar suele ser más suave), así que con `--2x` las salidas de
  `images-mojo` pueden ser algo más nítidas y pesar un poco más.
- Limitaciones: sin SVG (se saltan con aviso; usa `images`), sin `--info` ni
  `--lossless`, salida siempre de 8 bits por canal, solo el primer frame, y
  el redondeo de medidas puede diferir en 1 px del de ImageMagick. Usa una API
  privada de Mojo (`std.runtime._asyncrt.TaskGroup`, porque `parallelize` se
  movió al paquete MAX), así que una versión nueva de Mojo puede romper la
  compilación (probado con Mojo 1.2.0).

## info

`xtool info` muestra información del arsenal en un solo lugar:

- **Ruta del proyecto**, versión (leída de `pyproject.toml`), rama git y
  cantidad de comandos.
- **Ejecutable en uso**: qué `xtool` estás corriendo (venv del proyecto con
  `uv run` o instalación global editable) y cuál resuelve el PATH.
- **PATH**: si `~/.local/bin` está presente (y el comando exacto para
  agregarlo si falta).
- **Entorno**: versión de Python y presencia del `.env` (sin mostrar valores).

```bash
xtool info
```

## Autocompletado

### zsh (oh-my-zsh)

`completions/_xtool` es un completion nativo de zsh con descripciones y menú
interactivo, activo para `xtool` y su alias `x` (línea `#compdef xtool x`).
La lista de comandos se genera con el comando oculto
`xtool __complete` (formato `comando:descripción`), así que los tools nuevos
de `xtool/tools/` autocompletean sin tocar nada.

Activación: symlink en el fpath de oh-my-zsh (así se actualiza solo con
`xtool update`):

```bash
mkdir -p ~/.oh-my-zsh/custom/completions
ln -sf ~/projects/script/scripts/completions/_xtool ~/.oh-my-zsh/custom/completions/_xtool
```

Abrir terminal nueva (o `exec zsh`). Para zsh sin oh-my-zsh: poner el archivo
en un directorio del `fpath` antes de `compinit`.

### bash

El script `completions/xtool.bash` agrega autocompletado con TAB:

- `xtool <TAB>` — lista los comandos disponibles (se genera dinámicamente
  parseando la salida de `xtool`, así que los tools nuevos de `xtool/tools/`
  autocompletean sin tocar el script).
- `x <TAB>` — lo mismo, para el alias corto.
- `xtool help <TAB>` — los mismos comandos.
- `xtool emails <TAB>` — subcomandos (`server build watch extract`) y
  `xtool emails -<TAB>` — flags (`--port --no-install -h --help`).
- `xtool git-cherry <TAB>` — directorios (ruta del repo origen).
- `xtool replicate <TAB>` — aliases de destino (`all cl co cr mx home is lu
  me` + nombres completos) y flags (`--stash -y --yes --no-force`).

Activación: agregar al final del `~/.bashrc` (ajustar la ruta si el repo
vive en otro lugar):

```bash
source ~/projects/scripts/completions/xtool.bash
```

Y recargar la sesión (`source ~/.bashrc` o abrir terminal nueva). Para que
la completación dinámica funcione, `xtool` debe estar instalado y en el PATH.

### Qué completa zsh

- `xtool <TAB>`, `x <TAB>` y `xtool help <TAB>` / `x help <TAB>` — comandos
  con su descripción (menú navegable con las flechas).
- `xtool emails <TAB>` — subcomandos (`server build watch extract dist`) y
  flags (`--port --no-install`).
- `xtool git-cherry <TAB>` — directorios; segundo TAB hashes del repo origen.
- `xtool git-cherry-origin <TAB>` — directorios y flags (`--reset --current --min`).
- `xtool git-deploy <TAB>` — hashes recientes del repo actual + `HEAD~N`, y
  flags (`-y --yes -f --force --no-push`).
- `xtool replicate <TAB>` — aliases de destino con descripción y flags
  (`--stash -y --yes --no-force`).

## Actualizar / desinstalar

```bash
xtool update               # git pull del arsenal desde cualquier directorio
uv tool upgrade scripts    # tras cambiar dependencias en pyproject.toml
uv tool uninstall scripts  # elimina el comando xtool
```

## Desarrollo

Ejecutar sin instalar:

```bash
uv run --no-sync xtool
uv run --no-sync -m xtool.tools.git_diff
```
