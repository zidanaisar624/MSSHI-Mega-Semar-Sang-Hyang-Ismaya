---
name: path-to-origin
description: "Path to Origin (70/30 editorial guide): trace public creator references safely (Sherlock-inspired declarative manifest, zero login/WAF bypass) and enforce 3 user-original brief elements before Kiki-Chii production."
---

# Path to Origin (70/30 Content Lab & Multi-Bot Validator)

Use this skill across **Yukino**, **Sensei Shizuka**, **Val**, **Kiki-Chii**, and **Shikaku** whenever a user wants to study 1–5 public creator references (`<= 70%` abstract structural DNA: hook pattern, pacing, pillars, CTA mechanics) and turn them into genuinely original work (`>= 30%` concrete user material, audience/goal, and visible differentiator).

## Hard Rules (Zero Plagiarism, Zero Login/WAF Bypass)

1. **70/30 Editorial Gate:** Never treat `30%` as legal permission to copy assets or verbatim scripts. Every brief MUST provide all 3 user contributions AND explicit user approval (`brief_sha256` bound to sources & goal) before **Kiki-Chii** produces final scripts or assets:
   - `user_original_material` (concrete user project, experience, lab notes, or footage)
   - `audience_and_outcome` (specific audience & goal: `personal_branding`, `sales_conversion`, `recruitment_portfolio`, or `general_creation`)
   - `visible_differentiator` (where the user's piece deliberately diverges from references)
2. **Reject Verbatim Cloning:** Any request to copy a creator verbatim returns **0 final scripts** and offers one abstract structural pattern to build upon instead.
3. **Honest Evidence Boundaries:** Never bypass logins, paywalls, WAFs, or CAPTCHAs and never read browser cookies. Label inaccessible sources `"belum dapat diperiksa"` and ask the user for their own caption or licensed clip. Never make 3-second hook claims without an inspectable licensed clip. Keep similar handles (e.g. `@kreator_senja` vs `@kreatorsenja_id`) as separate identities unless proven.
4. **Multi-Bot Coordination & Low-RAM Respect:**
   - In multi-bot relays, **Sensei Shizuka** consolidates missing details or unverified impact claims into **1 single question** to the user.
   - If **Val** already reviewed the sources, **Kiki-Chii** reuses Val's JSON handoff dossier; a second Council on Kiki-Chii requires separate budget approval.
   - In `light` (`4 GB RAM`) mode, Council calls remain **`0`**.
   - If a source is withdrawn or the goal changes after approval, invalidate the old approval hash and request fresh brief approval.

## CLI Commands (`0` paid model calls)

- `msshi origin status --json` — inspect Path to Origin registry & validator readiness.
- `msshi origin check-handle "kreator{?}id" --offline --json` — expand `{?}` variants (`_`, `-`, `.`) and validate platform regex locally in `0 ms`.
- `msshi origin validate-brief --input brief.json --json` — run the 70/30 brief validator, compute `brief_sha256`, and generate a clean `Val -> Kiki-Chii` handoff dossier.
- `msshi origin 3d-worksheet "karakter maskot kampus"` — generate Kiki-Chii's offline zero-GPU 3D concept/3-angle turnaround/storyboard/PBR worksheet (pairs with `notebooks/creative/MuZA_3D_Colab_Bridge.ipynb`).
