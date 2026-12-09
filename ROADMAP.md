# InsaneBot RoadMap

План реализации канонического банка `GD-001–307`.

## Правила

- Реализация идёт по разделу «Порядок реализации для своего сервера», а не по сквозному номеру пункта или расположению в каталоге.
- Один `GD` остаётся одной самостоятельной системой; варианты реализации входят в него.
- Сначала строятся фундаментальные сервисы, затем системы, которые от них зависят.
- `GD-001–027` относятся к историческому Batch 1. Исходный файл с точными названиями отсутствует, поэтому 1:1 восстановление canonical IDs не выполняется. Только уникальные требования, которые не дублируют существующие пункты, добавляются в соответствующие категории как `B1-*` requirements.
- Сквозная нумерация и каталог ниже сохраняются для отслеживания всех требований; это не обещание сделать всё в одном релизе.
- Целевая среда сейчас — один собственный сервер. Поддержку множества серверов, публичный dashboard и сетевой RPC не строим заранее, но соответствующие требования остаются в каталоге.
- Все существующие GD, B1-требования и подпункты сохраняются. Приоритеты и этапы можно менять, не удаляя и не перенумеровывая требования.

## Порядок реализации для своего сервера

Этот порядок важнее сквозной нумерации каталога ниже. Внутри этапов реализуем по одной самостоятельной системе за раз; перед началом сверяем её фактические зависимости с кодом.

### Этап 0 — Надёжное ядро и данные

Закрыть базовые проблемы запуска и хранения данных, чтобы новые функции не теряли настройки и состояние.

1. Проверить и валидировать обязательную конфигурацию на старте; затем по одному закрывать оставшиеся проблемы запуска, логов, ошибок и загрузки cogs.
2. Настроить минимальные тесты, чтобы новые функции и исправления проверялись до следующего шага.
3. ~~Подготовить storage/data layer и выполнить `B1-STORAGE` — резервное копирование и восстановление.~~ **DONE — project-relative SQLite path, Alembic-owned schema, verified online backups, staged restore with automatic pre-restore safety copy, and CLI confirmation implemented.**
4. ~~`GD-071` — per-server module toggles, channel/role allow-lists, generic module settings, and configuration import/export implemented.~~ **DONE — feature-specific settings schemas and behavior are implemented with their respective future modules.** Затем `GD-118` — базовая проверка участников.
5. Подключить CI, lint, security scanning и воспроизводимые зависимости (`GD-222–225`); остальные процессы вклада и релиза (`GD-226`, `GD-228`) нужны по мере появления соответствующей разработки.

Уже закрытые RuntimeInfo, multi-instance lifecycle и Core RPC остаются закрытыми, но не должны задерживать пользовательские функции. RPC пока внутрипроцессный; сетевой транспорт не нужен для текущего сценария.
Схема БД управляется Alembic: перед первым использованием новой установки и после изменений схемы выполните `alembic upgrade head` из каталога проекта. Импорт Python-модуля БД больше не создаёт схему автоматически.

### Этап 1 — Безопасная модерация и аудит

Сначала общие проверки доступа, затем действия модерации, затем история и автоматизация.

1. Основа доступа и безопасного выполнения: `GD-302`, `GD-116`, `GD-117`, `GD-119`, `GD-128`, `GD-137`, `GD-142`.
2. Фоновая инфраструктура (`GD-015`), необходимая для временных наказаний.
3. Сервис модерации (`GD-135`), журнал/кейсы (`GD-060`, `GD-136`, `GD-216–221`, `GD-297`) и базовые команды модерации из `GD-120–148`.
4. Временные наказания и остальные расписания: `GD-130`, `GD-134`, `GD-156`, `GD-194`, `GD-197–199`, `GD-285`, `GD-289`.
5. Фильтры, lockdown и реагирование на инциденты: `GD-084–092`, `GD-296`, `GD-298`.

### Этап 2 — Повседневная жизнь сервера

Функции, которые помогают участникам и администрации каждый день:

1. Роли, приветствие и серверные инструменты: `GD-057`, `GD-070`, `GD-161–164`, `GD-258`, `GD-286`, `GD-287`.
2. Тикеты, обращения и заявки: `GD-149–160`, `GD-188–193`, `GD-299`.
3. Утилиты и настройка поведения сервера: `GD-065–072`, `GD-237–248`, `GD-253–256`, `GD-293–294`, `GD-301`.
4. Голосовые и социальные функции: `GD-055`, `GD-058–059`, `GD-169–174`, `GD-247`, `GD-288`, `GD-300`, `GD-306`.

### Этап 3 — Прогрессия, статистика и развлечения

Добавлять эти системы после надёжного хранения и базовых серверных сценариев:

1. Статистика и аналитика: `GD-056`, `GD-175–187`, `GD-250–252`, `GD-257`, `GD-307`.
2. Прогрессия: `GD-165–168`.
3. Экономика: `GD-028–054`.
4. Игры и Trivia: `GD-093–115`, `GD-259`.
5. Остальные социальные взаимодействия из `GD-170–174` и `GD-306`, если они нужны серверу.

### Этап 4 — Внешние сервисы и музыка

Интеграции требуют секретов, фоновых задач и обработки отказов, поэтому идут после базового ядра:

1. Внешние сервисы и управление интеграциями: `GD-200–203`.
2. Музыкальный/медиа backend и его lifecycle: `GD-073–083`.
3. Мониторинг трансляций и API: `GD-205–215`.

### Этап 5 — Долгосрочные и необязательные системы

Не блокируют создание отличного сервера. Берёмся за них, когда появится конкретная потребность:

1. Web/dashboard и control plane: `GD-202`, `GD-260–284`, `GD-290–292`, `GD-295`.
2. Глобальная рассылка и расширенные установки: `GD-303–305`.
3. Discord Activities: сохранить и проработать после проверки исходных требований.
4. Перенос на другие серверы — отдельное решение на будущее, а не требование текущей архитектуры.

Некоторые GD намеренно упомянуты в нескольких контекстах каталога или этапов, если система пересекает области. Реализуем её один раз, сохраняя канонический ID.

## 1. Foundation / Core infrastructure

База, без которой остальные системы будут постоянно переделываться.

**1.** ~~`GD-001–027`~~ — **~~legacy historical block; audited — unique Batch 1 requirements redistributed below; original 1:1 GD mapping remains unavailable~~ **DONE — Batch 1 systems audited and redistributed into the roadmap.****

**2.** ~~`B1-CORE` — **Runtime information / diagnostics** — единый слой информации о состоянии и окружении бота для диагностики.~~ **DONE — RuntimeInfo + /runtime diagnostics implemented.**

**3.** ~~`B1-CORE` — **Multi-instance lifecycle** — управление жизненным циклом нескольких экземпляров бота/воркеров.~~ **DONE — start/stop/restart lifecycle for multiple instances implemented.**

**4.** ~~`B1-CORE` — **Core RPC** — внутреннее взаимодействие между экземплярами бота в одном процессе.~~ **DONE — typed RPC requests/responses, request IDs, handler registry, dispatch, and structured error codes implemented. Cross-process transport is deferred until needed.**

**5.** `B1-CORE` — **Localization / timezone infrastructure** — единые локаль, язык и часовой пояс для серверов/пользователей.

~~`B1-CORE` — **Startup configuration validation** — проверка обязательных параметров конфигурации до запуска бота с понятным сообщением об ошибке.~~ **DONE — startup now rejects a missing or blank main bot token with an actionable error.**

**6.** `GD-041` — Economy API

**7.** ~~`GD-071` — Per-server module configuration~~ — **DONE — per-server module enable/disable, channel/role allow-lists, generic module-specific JSON settings, reset, view, and versioned import/export implemented.** Concrete feature-specific setting schemas are owned by the corresponding modules.

**8.** `GD-135` — Moderation service layer

**9.** `GD-194` — Persistent scheduled event instances

**10.** `GD-197` — Recurring events

**11.** `GD-201` — Integration management/configuration

**12.** `GD-203` — Bot API for integrations

**13.** `GD-222` — Automated test CI

**14.** `GD-223` — Separate lint pipeline

**15.** `GD-224` — Code security scanning

**16.** `GD-225` — Reproducible dependency set

**17.** `GD-226` — Automated contribution metadata checks

**18.** `GD-228` — Staged release workflow

## 2. Discord data / server core

Основные сущности и операции Discord.

**19.** ~~`B1-STORAGE` — **Backup / restore** — резервное копирование и восстановление persistent data.~~ **DONE — use `python -m bot.storage.backup backup`; restore only while the bot is stopped with `python -m bot.storage.backup restore <backup-path> --confirm`.**

**20.** `GD-056` — Server counters

**21.** `GD-118` — Member/User validation

**22.** `GD-175` — Server counters extension

**23.** `GD-176` — User activity statistics

**24.** `GD-178` — Server growth statistics

**25.** `GD-180` — Channel activity statistics

**26.** `GD-183` — Personal/server stats cards

**27.** `GD-186` — Voice time statistics

**28.** `GD-258` — Server information card

**29.** `GD-286` — Nickname management

**30.** `GD-287` — Role inspection

## 3. Permissions / access / security foundation

До сложной модерации и web-control-plane.

**31.** `GD-302` — Access Control / Allowlist / Blocklist

**32.** `GD-116` — Hierarchical moderation checks

**33.** `GD-117` — Self/bot targeting protection

**34.** `GD-119` — Discord moderatability checks

**35.** `GD-128` — Required moderation reason

**36.** `GD-137` — Safe default reasons

**37.** `GD-142` — Destructive-action rate limits

**38.** `GD-273` — Discord identity for web authentication

**39.** `GD-274` — Route-level authorization boundaries

**40.** `GD-275` — Web authentication middleware

**41.** `GD-276` — XSS-safe Markdown pipeline

**42.** `GD-277` — Safe external URL fallback

## 4. Scheduler / background lifecycle

**43.** `GD-015` — Background task infrastructure from historical foundation

**44.** `GD-130` — Default tempban duration

**45.** `GD-134` — Timed mute/unmute

**46.** `GD-156` — Ticket follow-up notification

**47.** `GD-194` — Persistent scheduled event instances

**48.** `GD-197` — Recurring events

**49.** `GD-198` — QOTD/daily task events

**50.** `GD-199` — Temporary server events

**51.** `GD-285` — Named persistent server countdowns

**52.** `GD-289` — Scheduled Role with Manual Override

## 5. Moderation

**53.** `GD-120` — Warning system

**54.** `GD-121` — Warning points automation

**55.** `GD-122` — Configurable warn workflow

**56.** `GD-123` — Username/name history

**57.** `GD-124` — Safe rename

**58.** `GD-125` — Anti-repeat message protection

**59.** `GD-126` — Mention spam detection

**60.** `GD-127` — Reinvite after unban

**61.** `GD-129` — Ban message deletion policy

**62.** `GD-131` — Ban DM customization

**63.** `GD-132` — Mute implementation modes

**64.** `GD-133` — Channel-scoped mute

**65.** `GD-138` — Timeout presets

**66.** `GD-139` — UnTimeout validation

**67.** `GD-140` — Mass moderation with partial results

**68.** `GD-141` — Mass moderation input normalization

**69.** `GD-143` — Safe purge

**70.** `GD-144` — Bot-message cleanup

**71.** `GD-145` — Duplicate message cleanup

**72.** `GD-146` — Channel lock/unlock

**73.** `GD-147` — Staff DM

**74.** `GD-148` — Moderation send-message utility

## 6. Modlog / audit

**75.** `GD-060` — Moderation case history

**76.** `GD-136` — Moderation case records

**77.** `GD-216` — Sequential moderation case numbering

**78.** `GD-217` — Moderation case lookup

**79.** `GD-218` — Moderation case editing audit

**80.** `GD-219` — Human-readable case timestamps

**81.** `GD-220` — Configurable case rendering

**82.** `GD-221` — Typed moderation cases

**83.** `GD-179` — Moderation statistics

**84.** `GD-297` — Modlog Suppression Tokens

## 7. Advanced security / incident response

**85.** `GD-084` — Hierarchical content filter

**86.** `GD-085` — Nickname/display-name filtering

**87.** `GD-086` — Rate-based filter enforcement

**88.** `GD-087` — Exact/normalized filter matching

**89.** `GD-088` — Extended filter pipeline

**90.** `GD-089` — Filter enforcement + moderation case

**91.** `GD-090` — Automod immunity

**92.** `GD-091` — Compiled filter-pattern cache

**93.** `GD-092` — Large filter-rule management

**94.** `GD-296` — Emergency Server Lockdown

**95.** `GD-298` — Compromise-response Preset

## 8. Community / roles / social

**96.** `GD-057` — Self-service role panels

**97.** `GD-161` — Self-role toggle

**98.** `GD-162` — Self-role catalog

**99.** `GD-163` — Self-role administration

**100.** `GD-164` — Managed role editing

**101.** `GD-055` — Join-to-create voice channels

**102.** `GD-058` — Birthday system

**103.** `GD-059` — User notes

**104.** `GD-070` — Welcome / goodbye messages

**105.** `GD-169` — Family/social relations

**106.** `GD-170` — AFK status

**107.** `GD-171` — Social interaction

**108.** `GD-172` — Social relationships

**109.** `GD-173` — Social compatibility

**110.** `GD-174` — Social leaderboard

**111.** `GD-288` — Linked Accounts / Alternate Accounts

**112.** `GD-300` — Invite Tracking & Statistics

**113.** `GD-301` — Starboard

**114.** `GD-306` — Social Relations / Interactions

## 9. Utility / customization

**115.** `GD-065` — Custom commands

**116.** `GD-066` — Custom command aliases / shortcuts

**117.** `GD-067` — Keyword / trigger auto-responses

**118.** `GD-068` — Custom response placeholders

**119.** `GD-069` — Custom embeds

**120.** `GD-072` — Randomized custom command responses

**121.** `GD-237` — Dynamic permission-aware help menu

**122.** `GD-238` — Per-channel command cooldown

**123.** `GD-239` — Channel-wide quiet mode

**124.** `GD-240` — Persistent interactive counters

**125.** `GD-241` — Structured message archive export

**126.** `GD-242` — Filtered bulk message cleanup

**127.** `GD-243` — Emoji jumbo renderer

**128.** `GD-244` — Global custom emoji inspector

**129.** `GD-245` — URL redirect safety inspection

**130.** `GD-246` — Fuzzy category resolution

**131.** `GD-247` — Temporary private talk rooms

**132.** `GD-248` — Server to-do list

**133.** `GD-253` — Configurable server prefix

**134.** `GD-254` — RSS feed alias/catalog access

**135.** `GD-256` — Bitly shorten/expand utility

**136.** `GD-293` — Source Links for Commands / Cogs

**137.** `GD-294` — Moderation-only Echo / Embed Relay

**138.** `GD-303` — Global Broadcast

## 10. Tickets / reports / applications

**139.** `GD-149` — Ticket panel

**140.** `GD-150` — One active ticket per user

**141.** `GD-151` — Ticket claim/unclaim

**142.** `GD-152` — Ticket priority

**143.** `GD-153` — Ticket close states

**144.** `GD-154` — Ticket rename

**145.** `GD-155` — Ticket participants management

**146.** `GD-157` — Ticket transcript

**147.** `GD-158` — Custom ticket message

**148.** `GD-159` — Ticket limits

**149.** `GD-160` — Multiple ticket systems

**150.** `GD-188` — Built-in user reports

**151.** `GD-189` — Report server selection

**152.** `GD-190` — Report anti-spam windows

**153.** `GD-191` — Report attachments

**154.** `GD-192` — Report staff communication tunnel

**155.** `GD-193` — Sequential report numbering

**156.** `GD-299` — Applications / Staff Application Workflow

## 11. Progression / statistics

**157.** `GD-165` — Message XP progression

**158.** `GD-166` — Level role rewards

**159.** `GD-167` — Server leveling configuration

**160.** `GD-168` — Progression rank leaderboard

**161.** `GD-177` — Activity leaderboards

**162.** `GD-181` — Activity heatmap

**163.** `GD-182` — Period statistics

**164.** `GD-184` — Game statistics

**165.** `GD-185` — Invite statistics

**166.** `GD-186` — Voice time statistics

**167.** `GD-187` — Statistics visualization

**168.** `GD-250` — Weekly guild statistics reset

**169.** `GD-251` — Command-usage statistics

**170.** `GD-252` — Rank-specific leaderboard

**171.** `GD-257` — User points leaderboard surface

**172.** `GD-307` — Statistics / Analytics

## 12. Economy

**173.** `GD-028` — Basic user balance

**174.** `GD-029` — Wallet/bank separation

**175.** `GD-030` — Economy shop/inventory

**176.** `GD-031` — Discord-role shop

**177.** `GD-032` — Periodic monetary rewards

**178.** `GD-033` — Role-based periodic reward

**179.** `GD-034` — Active work income

**180.** `GD-035` — Beg

**181.** `GD-036` — P2P currency transfer

**182.** `GD-037` — Administrative balance management

**183.** `GD-038` — Maximum balance limit

**184.** `GD-039` — Max-balance payout correction

**185.** `GD-040` — Economy leaderboard

**186.** `GD-042` — Paid actions integration

**187.** `GD-043` — Rewards from other systems

**188.** `GD-044` — Risky currency theft

**189.** `GD-045` — Crime / risk-reward

**190.** `GD-046` — Mine

**191.** `GD-047` — Fishing

**192.** `GD-048` — Hunt

**193.** `GD-049` — Gambling / slot machine

**194.** `GD-050` — Global vs server economy mode

**195.** `GD-051` — Currency name configuration

**196.** `GD-052` — Economy reset

**197.** `GD-053` — Inactive economy record cleanup

**198.** `GD-249` — Scaled points lottery

## 13. Games / Trivia / Fun

**199.** `GD-093` — Mini-game catalog

**200.** `GD-094` — Casino game section

**201.** `GD-095` — Independent mini-games

**202.** `GD-096` — Game rankings/statistics

**203.** `GD-097` — Daily game challenges

**204.** `GD-098` — Game economic rewards

**205.** `GD-099` — Mixed trivia pool

**206.** `GD-100` — Custom trivia sets

**207.** `GD-101` — Trivia-set configuration

**208.** `GD-102` — Trivia victory condition

**209.** `GD-103` — Trivia timers

**210.** `GD-104` — Bot participant in Trivia

**211.** `GD-105` — Trivia response UX

**212.** `GD-106` — Trivia answer matching

**213.** `GD-107` — Conditional Trivia reward

**214.** `GD-108` — Persistent Trivia statistics

**215.** `GD-109` — Channel-scoped concurrent Trivia

**216.** `GD-110` — Forced Trivia stop

**217.** `GD-111` — Async game-session lifecycle

**218.** `GD-112` — Fun command layer

**219.** `GD-113` — Random choice/response utilities

**220.** `GD-114` — Random media/fact fun

**221.** `GD-115` — Fun user/media transformations

**222.** `GD-259` — Per-answer visual variation

## 14. Music / external media

**223.** `GD-073` — Managed external media/audio node

**224.** `GD-074` — Automatic media-node runtime installation

**225.** `GD-075` — Managed-node configuration generation

**226.** `GD-076` — External-process environment preflight

**227.** `GD-077` — Runtime-check cache

**228.** `GD-078` — Managed-node resource control

**229.** `GD-079` — Readiness by stdout/logs

**230.** `GD-080` — External-process lifecycle manager

**231.** `GD-081` — Node plugin diagnostics

**232.** `GD-082` — Managed/unmanaged backend mode

**233.** `GD-083` — Reset managed backend settings

**234.** `GD-200` — External service integrations

**235.** `GD-205` — Multi-provider stream monitoring

**236.** `GD-206` — Multiple independent stream alerts

**237.** `GD-207` — Transition-based live alerts

**238.** `GD-208` — YouTube stream filtering

**239.** `GD-209` — Configurable stream mentions

**240.** `GD-210` — Stream watch action

**241.** `GD-211` — Stream API quota control

**242.** `GD-212` — Stream OAuth token refresh

**243.** `GD-213` — Shared stream credentials migration

**244.** `GD-214` — Missing-secret owner warning

**245.** `GD-215` — Resilient stream polling

## 15. Web / dashboard / advanced control plane

**246.** `GD-202` — Integration dashboard/web interface

**247.** `GD-260` — Web normalized DTO layer

**248.** `GD-261` — Privacy-aware public user profile

**249.** `GD-262` — Public server listing

**250.** `GD-263` — Web timestamps

**251.** `GD-264` — Versioned extension gallery

**252.** `GD-265` — Human-readable extension scopes

**253.** `GD-266` — Extension web administration

**254.** `GD-267` — Web dashboard control plane

**255.** `GD-268` — Web command configuration matrix

**256.** `GD-269` — Preserve untouched configuration fields

**257.** `GD-270` — Transactional dashboard save

**258.** `GD-271` — Dashboard destructive-action endpoint

**259.** `GD-272` — Dashboard statistics surface

**260.** `GD-278` — Controller/route/API separation

**261.** `GD-279` — Route-level feature namespaces

**262.** `GD-280` — Public content surface isolation

**263.** `GD-281` — Maintainer operational dashboard

**264.** `GD-282` — Web server lifecycle isolation

**265.** `GD-283` — Graceful missing remote entities

**266.** `GD-284` — Bulk mutual-guild resolution

**267.** `GD-292` — Persistent REPL / Eval Environment

**268.** `GD-290` — Multi-source Latency Healthcheck

**269.** `GD-291` — WebSocket Event-rate Diagnostics

**270.** `GD-295` — API Diff / Reconciliation Sync

**271.** `GD-304` — Installation Serverlock

**272.** `GD-305` — User Reports

## 16. Discord Activities / final large systems

**273.** `GD-093–111` — game architecture already prepared above

**274.** `GD-303` — Global Broadcast

**275.** `GD-304` — Installation Serverlock

**276.** `GD-307` — Statistics / Analytics

**277.** Discord Activities canonical system from CorwinDev source (`COR-303`, `COR-336–337`)

## Implementation principle

Внутри каждого этапа порядок сверху вниз — ориентир зависимостей. Если при реализации конкретной системы выясняется новая зависимость, RoadMap корректируется, но канонические IDs не перенумеровываются.

### Текущий этап

**Этап 0 — Надёжное ядро и данные: [~] В РАБОТЕ**

Аудит текущих исходников выполнен; исправлены project-relative пути БД/cogs, повторное добавление logging handler, потеря traceback при обработке ошибок и отсутствие стека при ошибке старта инстанса. Импорт модуля БД больше не создаёт таблицы в обход Alembic; миграции проверены на новой и уже существующей схеме.

Аудит также выявил отсутствие ограничения доступа на изменение extensions; команды load/unload/reload теперь доступны только владельцу бота.

Уже реализованы базовая структура `main.py` / `bot/` / `cogs/`, `InteractionBot`, загрузка extensions, конфигурация через `.env` с проверкой обязательного токена, SQLAlchemy/Alembic foundation, модель `User`, логирование, обработка ошибок загрузки, защищённый cog manager, RuntimeInfo, multi-instance lifecycle, внутрипроцессный RPC, начальный набор тестов и `B1-STORAGE`.

**Тесты:** 33 unit tests проходят. Для `GD-071` реализованы server-scoped enable/disable, channel/role allow-lists, generic JSON-настройки модулей, просмотр/сброс настроек и версия экспорта/импорта. Импорт полностью заменяет конфигурацию только для того же guild ID, проверяет формат и структуру до записи, ограничен 1 MiB и требует явного `confirm=true`; экспорт выдаётся JSON-файлом. Пустой список channel/role allow-list не ограничивает доступ; при заданных списках нужны разрешённый канал и хотя бы одна разрешённая роль. Manage Server обходит channel/role restrictions, но не выключенный модуль. Настройки хранятся в JSON-поле `guild_settings`; миграция не нужна. Конкретные схемы настроек экономики/XP/tickets будут добавлены вместе с соответствующими функциями, так как этих модулей пока нет. **`GD-071` отмечен DONE как инфраструктура per-server configuration. Следующая задача: `GD-118` — проверка участников.** Обязательную токен-конфигурацию также считаем выполненной. Остальные элементы CI/release остаются в соответствующем пункте и не объявляются выполненными.
