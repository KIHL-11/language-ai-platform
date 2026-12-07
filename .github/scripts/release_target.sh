#!/usr/bin/env bash
# Exact-version target for the release gate. One source of truth for WHAT is
# tested, re-derived and re-checked by every job instead of hard-coded SHAs.
#
#   release_target.sh resolve  -> reads the live main tip and PR heads, writes
#                                 mode/main_sha/prs/heads to $GITHUB_OUTPUT
#   release_target.sh build    -> puts the current repository at the candidate:
#                                 main itself, or main + --no-ff merges of the
#                                 PR heads in order (deterministic commit), and
#                                 writes app_sha/app_tree
#   release_target.sh verify   -> like build, then requires the commit and tree
#                                 to equal EXPECT_APP_SHA / EXPECT_APP_TREE
#   release_target.sh recheck  -> fails unless main and every PR head are still
#                                 exactly what was resolved (stale baseline)
#   release_target.sh live     -> final read for the gate verdict: main and the
#                                 PR heads, with closed/retargeted/foreign PRs
#                                 reported as ineligible (never exits early)
#
# Inputs (environment): GH_TOKEN, GITHUB_REPOSITORY, EVENT_NAME, SELF_SHA,
# SELF_REF, EVENT_PR, EVENT_PR_HEAD, IN_TARGET, IN_EXPECTED_MAIN,
# IN_EXPECTED_HEADS; for build/verify/recheck: MAIN_SHA, PRS, HEADS.
# A candidate never leaves the runner: nothing is pushed.
set -euo pipefail

repo="${GITHUB_REPOSITORY:?}"
sha_re='^[0-9a-f]{40}$'

die() { echo "::error::$*"; exit 1; }
live_main() { gh api "repos/$repo/git/ref/heads/main" --jq .object.sha; }
out() { echo "$1=$2"; [ -n "${GITHUB_OUTPUT:-}" ] && echo "$1=$2" >> "$GITHUB_OUTPUT"; return 0; }

pr_head() {
  # Live head of an open same-repository PR into main, returned in PR_HEAD
  # (not via command substitution, so a refusal is printed and exits the script).
  local pr="$1" info
  info="$(gh api "repos/$repo/pulls/$pr" --jq '[.state, .base.ref, .head.repo.full_name, .head.sha] | @tsv')"
  local state base head_repo head
  IFS=$'\t' read -r state base head_repo head <<< "$info"
  [ "$state" = "open" ] || die "PR #$pr is $state, not open"
  [ "$base" = "main" ] || die "PR #$pr targets $base, not main"
  [ "$head_repo" = "$repo" ] || die "PR #$pr comes from $head_repo; only same-repository PRs can be certified"
  [[ "$head" =~ $sha_re ]] || die "PR #$pr has no valid head"
  PR_HEAD="$head"
}

resolve() {
  local main mode prs="" heads=""
  main="$(live_main)"
  [[ "$main" =~ $sha_re ]] || die "cannot read main"
  case "${EVENT_NAME:?}" in
    push)
      [ "${SELF_REF:-}" = "refs/heads/main" ] || die "push runs certify main only (got ${SELF_REF:-?})"
      [ "${SELF_SHA:?}" = "$main" ] || die "this push ($SELF_SHA) is no longer main ($main): a newer run certifies main"
      mode=main ;;
    pull_request)
      mode=pr; prs="${EVENT_PR:?}"
      pr_head "$prs"; heads="$PR_HEAD"
      [ "$heads" = "${EVENT_PR_HEAD:?}" ] || die "PR #$prs moved to $heads after this run was queued; the newer run certifies it" ;;
    workflow_dispatch)
      local target="${IN_TARGET:-main}"
      if [ "$target" = "main" ]; then
        mode=main
      else
        mode=pr
        for pr in $target; do
          [[ "$pr" =~ ^[1-9][0-9]*$ ]] || die "target must be 'main' or PR numbers, got '$pr'"
          pr_head "$pr"
          prs="${prs:+$prs }$pr"; heads="${heads:+$heads }$PR_HEAD"
        done
        [ -n "$prs" ] || die "no PR numbers in target"
      fi ;;
    *) die "unsupported event ${EVENT_NAME}" ;;
  esac
  if [ -n "${IN_EXPECTED_MAIN:-}" ] && [ "$IN_EXPECTED_MAIN" != "$main" ]; then
    die "main is $main, not the expected ${IN_EXPECTED_MAIN}"
  fi
  if [ -n "${IN_EXPECTED_HEADS:-}" ] && [ "$IN_EXPECTED_HEADS" != "$heads" ]; then
    die "PR heads are '$heads', not the expected '${IN_EXPECTED_HEADS}'"
  fi
  out mode "$mode"; out main_sha "$main"; out prs "$prs"; out heads "$heads"
}

build() {
  : "${MAIN_SHA:?}"
  local missing=()
  for sha in "$MAIN_SHA" ${HEADS:-}; do
    git cat-file -e "$sha^{commit}" 2>/dev/null || missing+=("$sha")
  done
  if [ "${#missing[@]}" -gt 0 ]; then
    git fetch --quiet --no-tags origin "${missing[@]}" || die "cannot fetch ${missing[*]}"
  fi
  git -c advice.detachedHead=false checkout --quiet --force --detach "$MAIN_SHA"
  local i=0 heads=(${HEADS:-}) prs=(${PRS:-})
  [ "${#heads[@]}" = "${#prs[@]}" ] || die "PRS and HEADS differ in length"
  for head in "${heads[@]}"; do
    # Fixed identity and dates: the same inputs always give the same commit,
    # so every job can rebuild the candidate and prove it is the one resolved.
    GIT_AUTHOR_NAME="release gate" GIT_AUTHOR_EMAIL="release-gate@invalid" \
    GIT_COMMITTER_NAME="release gate" GIT_COMMITTER_EMAIL="release-gate@invalid" \
    GIT_AUTHOR_DATE="1970-01-01T00:00:00+0000" GIT_COMMITTER_DATE="1970-01-01T00:00:00+0000" \
      git -c commit.gpgsign=false -c merge.log=false merge --quiet --no-ff --no-edit \
        -m "release gate candidate: #${prs[$i]} ${head}" "$head" \
      || die "PR #${prs[$i]} (${head}) does not merge cleanly into the candidate"
    i=$((i + 1))
  done
  out app_sha "$(git rev-parse HEAD)"
  out app_tree "$(git rev-parse 'HEAD^{tree}')"
}

verify() {
  build
  local sha tree
  sha="$(git rev-parse HEAD)"; tree="$(git rev-parse 'HEAD^{tree}')"
  [ "$sha" = "${EXPECT_APP_SHA:?}" ] || die "rebuilt candidate $sha differs from the resolved $EXPECT_APP_SHA"
  [ "$tree" = "${EXPECT_APP_TREE:?}" ] || die "rebuilt tree $tree differs from the resolved $EXPECT_APP_TREE"
  git merge-base --is-ancestor "$MAIN_SHA" HEAD || die "candidate does not contain main $MAIN_SHA"
  for head in ${HEADS:-}; do
    git merge-base --is-ancestor "$head" HEAD || die "candidate does not contain $head"
  done
}

recheck() {
  : "${MAIN_SHA:?}"
  local main; main="$(live_main)"
  echo "resolved main: $MAIN_SHA"; echo "current main:  $main"
  [ "$main" = "$MAIN_SHA" ] || die "stale baseline: main moved from $MAIN_SHA to $main during the run"
  local i=0 heads=(${HEADS:-})
  for pr in ${PRS:-}; do
    pr_head "$pr"; local now="$PR_HEAD"
    echo "PR #$pr resolved ${heads[$i]} current $now"
    [ "$now" = "${heads[$i]}" ] || die "stale candidate: PR #$pr moved from ${heads[$i]} to $now during the run"
    i=$((i + 1))
  done
  echo "baseline unchanged"
}

live() {
  # Final read for the gate verdict: never exits early, so the verdict always
  # runs. A PR that is no longer open, no longer targets main or no longer
  # comes from this repository is reported as an "ineligible:#N:..." token,
  # which can never equal a resolved head SHA, so the verdict fails it as a
  # stale candidate instead of certifying a PR that cannot be merged into main.
  local main heads="" info state base head_repo head
  main="$(gh api "repos/$repo/git/ref/heads/main" --jq .object.sha 2>/dev/null || echo unreadable)"
  for pr in ${PRS:-}; do
    if info="$(gh api "repos/$repo/pulls/$pr" --jq '[.state, .base.ref, .head.repo.full_name, .head.sha] | @tsv' 2>/dev/null)"; then
      IFS=$'\t' read -r state base head_repo head <<< "$info"
      if [ "$state" = "open" ] && [ "$base" = "main" ] && [ "$head_repo" = "$repo" ] && [[ "$head" =~ $sha_re ]]; then
        heads="${heads:+$heads }$head"
      else
        heads="${heads:+$heads }ineligible:#$pr:${state:-?}:${base:-?}"
      fi
    else
      heads="${heads:+$heads }unreadable:#$pr"
    fi
  done
  out main "$main"; out heads "$heads"
}

case "${1:-}" in
  resolve) resolve ;;
  build) build ;;
  verify) verify ;;
  recheck) recheck ;;
  live) live ;;
  *) die "usage: release_target.sh resolve|build|verify|recheck|live" ;;
esac
