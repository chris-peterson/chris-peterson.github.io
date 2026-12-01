# What this is, and every recipe there is
[private]
default:
    @echo ""
    @echo "  Hub site for chris-peterson's project docs: shared theme, titlebar, blog"
    @echo ""
    @echo "  New here?   just docs     serve the site locally"
    @echo "  Broken?     just check    verify prerequisites"
    @echo ""
    @{{just_executable()}} --justfile {{justfile()}} --list --unsorted --list-heading '' --list-prefix '    '
    @echo ""
    @echo "  Everything under docs/ deploys to GitHub Pages on push to main."

# Serve docs/ locally and open it in a browser
[group('start here')]
docs:
    docsify serve docs --open

# Verify the tools the recipes call are on PATH, without changing anything
[group('start here')]
check:
    #!/usr/bin/env bash
    missing=0
    for tool in docsify python3 gh glab; do
        if command -v "$tool" >/dev/null; then
            printf '  ok       %s\n' "$tool"
        else
            printf '  missing  %s\n' "$tool"; missing=1
        fi
    done
    if [ -f ../chris-peterson/repo-viz.py ]; then
        echo "  ok       ../chris-peterson/repo-viz.py"
    else
        echo "  missing  ../chris-peterson/repo-viz.py (only figures needs it)"; missing=1
    fi
    gh auth status >/dev/null 2>&1 || { echo "  gh is not authenticated: gh auth login"; missing=1; }
    exit $missing

# Try the titlebar and breadcrumb as any project's site renders them, without leaving localhost
[group('start here')]
titlebar-demo project="pwsh-forge":
    python3 scripts/titlebar-demo.py --project {{quote(project)}}

# Refresh the post list in docs/blog/README.md from the files in docs/blog/
[group('write a post')]
refresh-blog:
    python3 scripts/refresh-blog.py

# routes stays unquoted so its ~ default still expands.
# Redraw a post's figures from fresh commit and change-request data: just figures docs/blog/<post>.md [routes]
[group('write a post')]
figures post routes="~/.tack/routes":
    #!/usr/bin/env bash
    set -euo pipefail
    work=$(mktemp -d)
    python3 ../chris-peterson/repo-viz.py --json --months 12 --no-open > "$work/repoviz.json"
    python3 scripts/export-cr-events.py "$work/cr-events.json" --since 2014-11-12
    python3 scripts/refresh-figures.py "$work/repoviz.json" "$work/cr-events.json" --post {{quote(post)}} --routes {{routes}}

# Refresh per-project language stats in docs/projects.yml from the GitHub API
[group('update the hub')]
refresh-languages:
    python3 scripts/refresh-languages.py
