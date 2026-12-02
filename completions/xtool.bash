# Autocompletado bash para xtool
# Fuente desde ~/.bashrc:
#   source ~/.local/share/xtool/completions/xtool.bash
#
# La lista de comandos se genera dinámicamente desde `xtool`
# (los tools nuevos en xtool/tools/ autocompletean solos).

_xtool() {
  local cur prev cmd commands
  COMPREPLY=()
  cur="${COMP_WORDS[COMP_CWORD]}"
  prev="${COMP_WORDS[COMP_CWORD-1]}"
  cmd="${COMP_WORDS[1]}"

  # Comandos: parsea la sección "Comandos disponibles:" de la salida de xtool
  commands="$(xtool 2>/dev/null | awk '/^Comandos disponibles:/{f=1;next} f&&NF{print $1}')"
  if [[ -z "$commands" ]]; then
    # Fallback estático si xtool no responde
    commands="emails git-cherry git-deploy git-diff git-pick git-replicate kill-port"
  fi
  commands="$commands help"

  if [[ $COMP_CWORD -eq 1 ]]; then
    COMPREPLY=( $(compgen -W "$commands" -- "$cur") )
    return 0
  fi

  case "$cmd" in
    help)
      COMPREPLY=( $(compgen -W "$commands" -- "$cur") )
      ;;
    emails)
      if [[ "$prev" == "--port" ]]; then
        return 0
      fi
      if [[ "$cur" == -* ]]; then
        COMPREPLY=( $(compgen -W "--port --no-install -h --help" -- "$cur") )
      elif [[ $COMP_CWORD -eq 2 ]]; then
        COMPREPLY=( $(compgen -W "server build watch extract" -- "$cur") )
      fi
      ;;
    git-cherry)
      if [[ "$cur" == -* ]]; then
        COMPREPLY=( $(compgen -W "-f --force -h --help" -- "$cur") )
      else
        # Acepta ruta de repo local o hash de commit
        COMPREPLY=( $(compgen -d -S/ -- "$cur") )
      fi
      ;;
    git-deploy)
      if [[ "$cur" == -* ]]; then
        COMPREPLY=( $(compgen -W "-y --yes -f --force --no-push -h --help" -- "$cur") )
      else
        # Commit o rango: hashes recientes del repo actual + atajos útiles
        COMPREPLY=( $(compgen -W "HEAD HEAD~1 HEAD~2 HEAD~3 $(git log --format='%h' -10 2>/dev/null)" -- "$cur") )
      fi
      ;;
    git-pick|pick)
      if [[ "$prev" == "--forget" ]]; then
        COMPREPLY=( $(compgen -W "$(xtool pick --history 2>/dev/null | awk '/^ +[0-9]+\)/{print $2}')" -- "$cur") )
      elif [[ "$prev" == "-r" || "$prev" == "--remote" ]]; then
        COMPREPLY=( $(compgen -W "$(git remote 2>/dev/null)" -- "$cur") )
      elif [[ "$cur" == -* ]]; then
        COMPREPLY=( $(compgen -W "--out --no-push -r --remote -x -y --yes --history --forget -h --help" -- "$cur") )
      else
        # Ramas locales y remotas (sin prefijo del remoto) + atajos de commit
        COMPREPLY=( $(compgen -W "$(git for-each-ref --format='%(refname:lstrip=2)' refs/heads 2>/dev/null) $(git for-each-ref --format='%(refname:lstrip=3)' refs/remotes 2>/dev/null) HEAD HEAD~1 HEAD~2" -- "$cur") )
      fi
      ;;
    git-replicate|replicate)
      if [[ "$cur" == -* ]]; then
        COMPREPLY=( $(compgen -W "--stash -y --yes --no-force -h --help" -- "$cur") )
      else
        # Aliases de destino + atajos de commit
        COMPREPLY=( $(compgen -W "all cl co cr mx home is islas lu lujo me symfony_chile symfony_colombia symfony_costarica symfony_mexico symfony_home symfony_islasgriegas symfony_lujo symfony_mediterraneo HEAD HEAD~1 HEAD~2" -- "$cur") )
      fi
      ;;
    git-diff|kill-port)
      # Sin opciones: no proponer nada
      ;;
    *)
      COMPREPLY=( $(compgen -f -- "$cur") )
      ;;
  esac
  return 0
}

complete -o bashdefault -o default -F _xtool xtool
complete -o bashdefault -o default -F _xtool x
