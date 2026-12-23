# Интерфейс Hypha: что сверено с кодом

Сверено с кодом ветки `stage` 2026-12-22 (upstream f2e1bbb0c). После каждого синка с
upstream перепроверить (раздел «Как перепроверить» в конце) и обновить дату.

## Адреса

| Что | Адрес |
|---|---|
| Вход / регистрация без пароля | `/auth/` |
| Вход по паролю | `/login/` |
| Выход | только кнопка «Log out» в меню пользователя (POST на `/logout/`) |
| Дашборд | `/dashboard/` |
| Все заявки (staff) | `/apply/submissions/all/` (`/apply/submissions/` редиректит сюда) |
| Заявка | `/apply/submissions/<id>/` |
| PDF заявки | `/apply/submissions/<id>/download/` |
| Выгрузка CSV: старт | кнопка «Export as CSV» (тот же список с `?format=csv` и текущими фильтрами) |
| Выгрузка CSV: статус | `/apply/submissions/all/submission-export-status/` |
| Выгрузка CSV: скачать | `/apply/submissions/all/submission-export-download/` (одноразово) |
| Wagtail admin | `/admin/` |

## Кнопки и поля заявителя

- Форма заявки: «Save draft», «Preview and submit» (включается JavaScript через пару
  секунд), на предпросмотре «Submit for review». Если на staging выключен
  `SUBMISSION_PREVIEW_REQUIRED`, вместо предпросмотра сразу «Submit for review».
- Повторная отправка после запроса информации: «Submit».

## Статусы workflow «Request» (одноэтапный, по умолчанию)

Как видит staff (в скобках, как видит заявитель, если отличается):

Draft → Need screening («Application Received») → Internal Review («<ORG_SHORT_NAME> Review», на staging
предположительно «eQ Review») → Ready for Discussion → Ready for Determination → Accepted /
Accepted but additional info required / Dismissed. Плюс «More information required».

Переходы (пункты в «Update status»): «Open Review», «Close Review», «Request More
Information», «Ready for Determination», «Accept», «Accept but additional info
required», «Dismiss», откаты с «(revert)».

## Статусы workflow «Request with external review»

Need screening → (Open Review) Internal Review → (Close Review) Ready for Discussion →
(Open External Review) External Review → (Close Review) Ready for Discussion →
(Ready for Determination) Ready for Determination → Accepted / Dismissed.

Кто может писать рецензию (`review`) на этапе:

| Этап | Staff | Reviewer |
|---|---|---|
| Need screening, Internal Review, Ready for Discussion, Ready for Determination | да | нет |
| External Review | да | да |

Видеть заявку (`view`) могут staff, заявитель и reviewer на всех этапах, кроме тех,
что скрыты от заявителя («Ready for Discussion», «Ready for Determination»). Дальше
видимость для рецензентов режут Reviewer Settings (ниже).

## Решение (determination)

Варианты: «Approved», «Dismissed», «More information requested». Кнопка «Add
determination».

## Блоки на странице заявки (staff)

«Screening decision», «Assign reviewers» / «Reviewers», «Update status», «Add a
review», «Add determination», «Create project» (если проекты включены), вкладка
Activity, комментарии с выбором видимости.

## Reviewer Settings (Wagtail admin → Apply → Reviewer Settings)

Поля: `submission` (All Submissions / Only reviewed Submissions), `state` (All States /
Only External review and higher / Only External review), `outcome` (All Outcomes /
All Outcomes Except Dismissed / Only Accepted), `assigned` (только назначенные),
`use settings` (включает всё перечисленное).

**По умолчанию `use settings` выключено: любой Reviewer видит и открывает все заявки.**

## Выгрузка CSV

- Право: `SUBMISSIONS_EXPORT_ACCESS_STAFF_ADMIN` (по умолчанию да) для группы Staff
  Admin, `SUBMISSIONS_EXPORT_ACCESS_STAFF` (по умолчанию нет) для обычного Staff.
- Асинхронно (Celery): «Export as CSV» с подтверждением → «Started CSV generation.» →
  кнопка скачивания и задача «Download exported submissions» в дашборде.
- Учитывает текущие фильтры и поиск списка.
- Колонки: «Application #», «URL», затем вопросы формы (именованные поля вроде названия,
  имени и e-mail заявителя, суммы впереди). Статуса, фонда, раунда, даты подачи нет.
- Скачивание одноразовое: после него выгрузка удаляется; у пользователя без выгрузки
  адрес скачивания даёт 404.
- Выгрузки выбранных галочками заявок нет. Массовые операции: смена статуса, рецензенты,
  удаление, анонимизация.

## Проекты (если `PROJECTS_ENABLED`)

- Статусы проекта: Draft → Internal approval → Contracting → Invoicing and reporting →
  Closing → Complete.
- Статусы счёта: Submitted, Resubmitted, Changes requested by staff, Changes requested
  by finance, Approved by staff, Approved by finance, Paid, Payment failed, Declined.
- Группы: Applicant, Staff, Reviewer, Staff Admin, Community reviewer, Approver,
  Finance, Contracting.

## Настройки окружения, от которых зависят сценарии

`ENFORCE_TWO_FACTOR` (2FA обязательна), `ENABLE_PUBLIC_SIGNUP` (регистрация с `/auth/`),
`PASSWORDLESS_LOGIN_TIMEOUT` / `PASSWORDLESS_SIGNUP_TIMEOUT` (900 с = 15 минут),
`PROJECTS_ENABLED`, `SUBMISSION_PREVIEW_REQUIRED`, `SUBMISSIONS_EXPORT_ACCESS_STAFF`,
`SUBMISSIONS_DRAFT_ACCESS_STAFF`, `REVIEW_RATE_CHOICES`, `HIJACK_ENABLE`. Значения на
staging агент не видит; если сценарий упирается в одну из них, спросить пользователя.

Почта: `hypha/settings/production.py` включает Mailgun, только если задан
`MAILGUN_API_KEY`; иначе Django шлёт по SMTP с настройками `EMAIL_*`. Наш staging
(на 2026-12-22) шлёт по SMTP через почтовый ящик команды, и письма **доставляются
по-настоящему**: на `@example.org` они не дойдут, а реальные адреса из базы staging их
получат. Поэтому тестовые учётные записи используют plus-адреса этого ящика (см.
`config.local.json`, там же хост и ящик). Тестовые письма уходят из ящика в тот же
ящик, поэтому искать их нужно по полному адресу получателя с `+`.

## Наблюдения прогона 2026-12-22 (staging)

- `ENFORCE_TWO_FACTOR` включён для всех, включая заявителей. Без 2FA доступны только
  форма конкурса, профиль и выход; дашборд, редактирование заявки, список заявок и
  `/admin/` показывают «Permission Denied: Two factor authentication required» (код 200).
- Форма заявки сначала отправляется на `/test500/`: это ловушка для ботов, адрес
  меняется после движения мыши, касания или клавиатуры. Агенту достаточно навести
  курсор или кликнуть в форму.
- В форме «Grant to Support Digital Resilience» нет поля для файла.
- Гость на `/admin/` уходит на `/auth/?next=/admin/`.
- Сброс пароля не шлёт письмо учётной записи без пароля (регистрация по ссылке):
  Django отбирает только записи с паролем. Для S8 шаг 5 нужна запись с паролем.
- Письма со ссылкой из `site.root_url` (приветствие, уведомление о входе) зависят от
  записи Wagtail Site; письма с адресом из запроса (черновик, подтверждение) нет.

## Не дефекты (так задумано)

- Рецензент видит все заявки, когда Reviewer Settings не включены (наблюдение, не BUG).
- В CSV нет колонок статуса, фонда, раунда, даты подачи.
- Нет выгрузки выбранных заявок.
- Повторное скачивание той же выгрузки даёт 404.
- «Preview and submit» неактивна первые секунды.
- Внешний рецензент не может писать рецензию до этапа «External Review».
- Названия статусов для заявителя отличаются от названий для staff («Application
  Received» вместо «Need screening»).
- Форма рецензии конкурса «Grant to Support Digital Resilience» (подтверждено командой
  2026-12-23): список No/Maybe/Yes (поле рекомендации) подписан «If approved, initial
  suggestions for integrating our services», под ним текстовое поле с той же подписью,
  переключатель видимости Private / Reviewers and Staff подписан «If additional
  information is needed to make a decision, what is it?». Поля оценки (score) в форме
  нет, поэтому в сводке «Overall Score -». В просмотре рецензии staff видит стандартные
  названия «Recommendation», «Comments», «Visibility». Всё это не дефект.

## Известный шум в консоли и сети

Пополнять по итогам прогонов, когда команда решила, что это не дефект. Сейчас пусто:
любая ошибка JavaScript или ответ 4xx/5xx записывается.

## Известные дефекты staging

- Логотип в шапке ведёт на «Site logo link» из Wagtail Settings → System settings (шаблон
  `base-apply.html`); запись Sites на логотип не влияет. Исправлено 2026-12-23: ссылка
  ведёт на https://stage-hypha.equalit.ie/. Проверять в каждом прогоне; если снова
  production, дефект «Серьёзный» (после синка с production настройки могут вернуться).
- Ссылки в письмах «Welcome» и «Successful login» строятся из записи Wagtail Sites
  (`site.root_url`). Исправлено 2026-12-23 (hostname stage-hypha.equalit.ie, порт 443).
  Проверять в каждом прогоне: ссылка в письме начинается с
  `https://stage-hypha.equalit.ie/`; иначе дефект «Серьёзный».

## Как перепроверить после синка

```bash
grep -rn "_(\"" hypha/apply/funds/workflows/definitions/single_stage.py hypha/apply/funds/workflows/definitions/single_stage_external.py | grep -i "display\|public\|transitions" | head -60
grep -rn "Add a review\|Add determination\|Create project\|Update status\|Screening decision\|Assign reviewers\|Export as CSV\|Download as PDF\|Preview and submit\|Submit for review\|Save draft" hypha/apply --include=*.html | wc -l
sed -n '/def export_submissions_to_csv/,/return csv_stream/p' hypha/apply/funds/utils.py
grep -n "SUBMISSIONS_EXPORT\|PROJECTS_ENABLED\|ENFORCE_TWO_FACTOR\|SUBMISSION_PREVIEW_REQUIRED" hypha/settings/base.py
grep -n "path(" hypha/apply/funds/urls.py | grep -i "export\|download"
```

Если что-то переименовано или убрано, поправить этот файл и `scenarios.md`.
