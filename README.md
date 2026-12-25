# NeuroSkyrim LE · НейроСкайрим

**[Установка и настройка на русском](docs/ru.md) · [Installation and configuration in English](docs/en.md)**

Голосовые диалоги с жителями классической Skyrim. Наведи прицел на стражника, включи микрофон клавишей **F7** и спроси «Сколько хочешь за молчание?». Он может назвать цену или отказать. Если договорились, проверь условия на экране и подтверди сделку клавишей **Y**.

Russian voice conversations for classic Skyrim. Ask a guard for a price, hire a travelling companion, or let two followers talk on the road. Dialogue uses nearby characters, remembered encounters and the current quest context. The game checks proposed actions before applying them.

> **Skyrim LE 1.9.32 · Windows x64 · SKSE Classic · Russian game and speech.**
> Интерфейс игры и разговоры рассчитаны на русский язык. English documentation covers the Russian build. SE, AE and VR are unsupported.

## Возможности / Features

| По-русски | In English |
| --- | --- |
| Микрофон, распознавание пауз, озвучка ответов и подавление эха | Microphone input, thinking pauses, voiced replies and echo filtering |
| Память встреч, характер, доверие и реакция свидетелей | Remembered encounters, personality, trust and witnesses |
| [Голосовой выбор реплик Skyrim](docs/ru.md#quests) в обычных и сюжетных диалогах, история ответов и журнал заданий | [Voice selection of live dialogue options](docs/en.md#quests), including story choices, remembered replies and quest journal |
| Показ предметов, подарки, торг и подтверждение обмена | Show items, give gifts, negotiate prices and confirm exchanges |
| До трёх личных спутников, своя группа и разговоры в пути | Up to three personal companions, a separate crew and travel chatter |
| Комментарии по ходу сюжета с ограничением действий в сценах | Story-aware comments with restricted actions during scripted scenes |

## С чего начать / Getting started

1. **[RU](docs/ru.md)** — требования, сборка, устройства, примеры фраз, настройки пауз и решение проблем.
2. **[EN](docs/en.md)** — requirements, build steps, devices, example phrases, pause settings and troubleshooting.

Сборка из исходников. Аудио обрабатывается локально. Текст и контекст отправляются в Codex и расходуют лимит учётной записи. Синтетические голоса могут отличаться от оригинальной озвучки.

Build from source. Speech recognition and synthesis run locally. Text and context go to Codex and count against your account allowance. Voices are synthetic and can differ from the original cast.

## Код / Source

| Directory | Contents |
| --- | --- |
| [launcher](launcher) | Windows launcher, audio routing, Codex bridge and session cleanup |
| [mod](mod) | Russian dialogue, ASR, TTS, memory, gameplay plugins and modified Sentient files |
| [native](native) | SKSE Classic plugin and game audio reference helper |
| [papyrus](papyrus) · [optional](optional) | Script sources and the optional adult-only integration, excluded by default |
| [tools](tools) · [tests](tests) | Build, dependency checks, local indexing and offline tests |

## Авторы и условия / Credits and terms

Русская адаптация **[AlexKutepov](https://github.com/AlexKutepov)** на основе [Sentient Oldrim](https://github.com/Booska9185/Sentient-Skyrim-LE) от **BooskTheBold / Booska9185**. Бесплатное некоммерческое распространение с указанием авторства и сохранением условий.

Unofficial adaptation of Sentient Oldrim. Free, non-commercial redistribution with attribution and the same terms. See [NOTICE](NOTICE.md) and [the original permissions](https://www.nexusmods.com/skyrim/mods/122807). Game files, model weights, user conversations and external mod archives are excluded.
