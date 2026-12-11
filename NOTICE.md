# NOTICE

Shoestring OEE
Copyright (C) 2026 Shoestring OEE contributors

This program is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License version 3 as published by the Free
Software Foundation (GPL-3.0-only). See [LICENSE](LICENSE).

The licence choice is **provisional** (see docs/05 §0). It was chosen so that
code from GPL-3.0-only upstream modules can be incorporated later without a
relicensing problem.

Shoestring OEE is a community project designed to fit the
[Digital Shoestring](https://www.digitalshoestring.net/) ecosystem. It is not an
official Digital Shoestring product.

## Incorporated upstream code

**None so far.** No source file in this repository has been copied or adapted
from a Digital Shoestring repository. When upstream code is incorporated, each
entry below must record: the upstream repository, source file, revision, original
licence, the modifications made, and any attribution requirements. Each copied
file must also keep its original notice and carry a header naming its origin.

| Upstream repository | Source file | Revision | Licence | Modifications | Attribution |
|---|---|---|---|---|---|
| (none yet) | | | | | |

## Upstream designs consulted (no code copied)

These repositories were studied during the Phase 1 audit. Some design ideas
informed this implementation, which was written independently:

| Repository | Revision audited | Licence | What informed the design |
|---|---|---|---|
| DigitalShoestringSolutions/DowntimeMonitoring | 10f5e05 | GPL-3.0 | Reason codes with planned/unplanned stop classification |
| DigitalShoestringSolutions/LocationTracking | 9dc4952 | GPL-3.0 | Job/product identity concepts |
| DigitalShoestringSolutions/ScrapMonitoring | fac3e45 | GPL-3.0 | Scrap and rework reason concepts |
| django_relational_db | v1.1.0 (753c520) | GPL-3.0-or-later | Django + DRF service layout |
| react_ui | v1.1.2 (6f7449d) | GPL-3.0 | React + react-bootstrap + react-query frontend layout |

The licence text in [LICENSE](LICENSE) is the unmodified GNU GPL version 3 text,
identical to the LICENSE files of the upstream repositories above.

## Third-party components

Runtime dependencies are used unmodified under their own licences, recorded in
their package metadata: Django and Django REST Framework (BSD-3-Clause),
drf-spectacular (BSD-3-Clause), gunicorn (MIT), psycopg (LGPL-3.0), WhiteNoise
(MIT), React (MIT), React Router (MIT), TanStack Query (MIT), Bootstrap and
React-Bootstrap (MIT). Container base images: PostgreSQL (PostgreSQL Licence),
Python (PSF), nginx (BSD-2-Clause), Node.js (MIT, build stage only).

Self-hosted font files (Latin subsets only, not loaded from a network at
runtime): Inter by The Inter Project Authors (SIL Open Font License 1.1,
`frontend/src/assets/fonts/inter-OFL.txt`) and Geist Mono by Vercel in
collaboration with basement.studio (SIL Open Font License 1.1,
`frontend/src/assets/fonts/geist-OFL.txt`).
