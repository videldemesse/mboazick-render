# MBOAZICK — moteur de rendu

Ce dépôt contient uniquement le code qui fabrique les vidéos et traitements audio de
[MBOAZICK](https://mboazick.com) sur les machines GitHub Actions :

- vidéos promo des sorties et préventes (`render-videos.yml`) ;
- vidéos lyrics et extraits (`lyric-videos.yml`) ;
- séparation voix / instrumental du Studio (`studio-stems.yml`) ;
- banc d'essai des beats IA (`banc-beats-ia.yml`) ;
- clips verticaux du kit de vote MBOAZICK Talent (`talent-clips.yml`) ;
- vidéos automatiques Talent, classement du jour et candidats par pays (`talent-videos.yml`), rangées sur la branche `talent-videos` (7 derniers jours, `index.json`).

Les tâches sont lancées par le site. Elles récupèrent leur travail auprès du site avec
le secret `MBOAZICK_RENDER_SECRET` (Settings → Secrets and variables → Actions) et lui
renvoient le résultat. Aucune clé ni donnée n'est stockée dans ce dépôt.

Police : Poppins (SIL Open Font License, voir `backend/content_video/assets/fonts/LICENSE.txt`).
