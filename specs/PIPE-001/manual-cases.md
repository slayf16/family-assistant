# PIPE-001 · Ручная приёмка

Все идентификаторы и числа ниже вымышлены. Исполнитель — независимый `manual_tester`. Используй Bash, Python 3.11+ и локальный браузер с отключённой сетью. Сопоставляй времена с UTC и фактически записанными интервалами. Сценарии затрагивают локальную роль оркестратора и чтение отчёта владельцем проекта. Действия супругов, права Telegram и внешние сервисы находятся вне этой спецификации.

Перед каждым кейсом выполни подготовку в отдельной оболочке из корня проекта. Копирование исключает Git, исходную историю и сгенерированные отчёты. Выход из оболочки удаляет только её временную копию. Сохрани наблюдения и статус `PASS`, `FAIL` или `BLOCKED` перед выходом.

```bash
export TZ=UTC
SRC="$PWD"
CASE_DIR=$(mktemp -d /tmp/pipe001-manual.XXXXXX)
trap 'cd / && rm -rf -- "$CASE_DIR"' EXIT
python3 - "$SRC" "$CASE_DIR/main" <<'PY'
from pathlib import Path
import shutil
import sys

source, target = map(Path, sys.argv[1:])

def ignored(directory, names):
    excluded = {".git", ".metrics"}
    if Path(directory) == source:
        excluded |= {"dashboard.html", "assistant-experiment.html"}
    return excluded.intersection(names)

shutil.copytree(source, target, ignore=ignored)
PY
cd "$CASE_DIR/main"
m() { python3 pipeline/metrics.py "$@"; }
date -u +%F
```

## TC-01 · Общая история двух деревьев

**AC-01, AC-04.** Роль оркестратора. Предусловие — чистая временная копия. Создай вторую копию, пустые каталоги `.git` в обеих копиях и подмени ответы Git в рамках этой оболочки. Настоящие worktree не создаются.

```bash
export PIPE_MAIN="$CASE_DIR/main" PIPE_ALT="$CASE_DIR/alt"
cp -R "$PIPE_MAIN" "$PIPE_ALT"
mkdir "$CASE_DIR/bin" "$PIPE_MAIN/.git" "$PIPE_ALT/.git"
cat > "$CASE_DIR/bin/git" <<'SH'
#!/bin/sh
if [ "$1" = "-C" ]; then cd "$2" || exit 1; shift 2; fi
case " $* " in
  *" worktree list "*)
    printf 'worktree %s\nHEAD %s\nbranch refs/heads/develop\n\nworktree %s\nHEAD %s\nbranch refs/heads/demo\n\n' \
      "$PIPE_MAIN" aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa \
      "$PIPE_ALT" aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa ;;
  *" --git-common-dir "*) printf '%s/.git\n' "$PIPE_MAIN" ;;
  *" --absolute-git-dir "*|*" --git-dir "*) printf '%s/.git\n' "$PIPE_MAIN" ;;
  *" --show-toplevel "*) pwd -P ;;
  *" --is-inside-work-tree "*) printf 'true\n' ;;
  *" HEAD "*) printf 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n' ;;
  *) exit 1 ;;
esac
SH
chmod +x "$CASE_DIR/bin/git"
export PATH="$CASE_DIR/bin:$PATH"

m start run_light light --task task_demo
cd "$PIPE_ALT"
m begin run_light copy orchestrator
m end run_light copy ok --tokens 5
m finish run_light completed --tokens 3
cd "$PIPE_MAIN"
m start run_second standard --task task_demo
m start run_full full
m show run_light
m show run_second
m show run_full
ls -1 .metrics/runs
test ! -e "$PIPE_ALT/.metrics"
```

**Ожидается.** В основном дереве три JSON. У `run_light` режим `light`, задача `task_demo`, статус `completed`, UTC-время начала и окончания и единственный этап `copy`. Старт второго прогона сохраняет первый. У `run_second` режим `standard` и та же задача. У `run_full` режим `full`, идентификатор задачи совпадает с идентификатором прогона. У первого прогона сохранён заданный Git SHA. Эта проверка подтверждает разрешение путей через подменённый Git, интеграция с настоящим worktree остаётся за отдельным прогоном. **Восстановление.** Выйди из оболочки.

## TC-02 · Время, исполнители и доработка

**AC-02.** Роль оркестратора. Предусловие — пустой журнал. Запусти перекрывающиеся этапы, явное ожидание и повторную попытку. Порядок и интервалы заданы командами. Используй записанные времена для расчёта, поскольку запуск процессов занимает дополнительное время.

```bash
m start timing full
m begin timing spec analyst --model demo-model --effort high
sleep 1
m begin timing cases manual_case_writer
sleep 1
m begin timing approval wait
sleep 2
m end timing approval ok --tokens 0
sleep 1
m end timing spec ok --tokens 4
m end timing cases failed --tokens 6
m begin timing cases2 manual_case_writer --rework
sleep 1
m end timing cases2 ok --tokens 2
m event timing accepted accept_pass
m finish timing completed --tokens 3 --ac-total 2 --ac-passed 2
m show timing
```

**Ожидается.** Все метки времени в UTC. Записаны роли, попытки 1 и 2 у `cases` и `cases2`. Заданные параметры ролей сохранены в `pipeline.profiles`. Фактические параметры `spec` равны `demo-model` и `high`, а у `cases` равны `null`. Время `active_s` равно интервалу от старта до завершения за вычетом `approval`, а `acceptance_s` — интервалу от старта до `accept_pass` за вычетом того же ожидания. В обоих расчётах перекрытие этапов учитывается один раз. Время ожидания соответствует `approval`, а время доработки соответствует `cases2`. Учитывай округление интерфейса. **Восстановление.** Выйди из оболочки.

## TC-03 · Исходы, первая приёмка и дефекты

**AC-03.** Роль оркестратора. Предусловие — пустой журнал. Воссоздай плановое согласование, повторный дефект и внеплановую помощь. Используй только синтетические исходы.

```bash
m start clean standard
m begin clean planned wait
m end clean planned ok --tokens 0
m event clean pass accept_pass
m finish clean completed --tokens 0
m start helped standard
m event helped assist intervention
m event helped pass accept_pass
m finish helped completed --tokens 0
m start reworked full
m event reworked first accept_fail
m event reworked same_bug defect
m event reworked same_bug defect
m event reworked second accept_pass
m finish reworked completed --tokens 0
m start no_accept light --partial
m finish no_accept completed
for outcome in failed cancelled blocked; do
  m start "$outcome" standard
  m finish "$outcome" "$outcome"
done
m start ongoing light
for run in clean helped reworked no_accept failed cancelled blocked ongoing; do
  m show "$run"
done
```

**Ожидается.** В сводке `clean` чистый, с нулём вмешательств. У `helped` одно вмешательство и `clean=false`. У `reworked` один дефект и `clean=false` после успешной повторной приёмки. У `no_accept` значение `clean=null`. Статусы последних четырёх прогонов соответственно `failed`, `cancelled`, `blocked` и `running`. **Восстановление.** Выйди из оболочки.

## TC-04 · Полнота расхода токенов

**AC-03, AC-06.** Роль оркестратора. Предусловие — пустой журнал. Заверши прогоны с известным и неизвестным расходом. В первом случае 10 токенов — собственный расход оркестратора, а 7 и 5 — эксклюзивный расход этапов.

```bash
m start known full
m begin known nested coder
m begin known review code_reviewer
m end known review ok --tokens 5
m end known nested ok --tokens 7
m event known pass accept_pass
m finish known completed --tokens 10
m start unknown full
m begin unknown impl coder
m end unknown impl ok
m event unknown pass accept_pass
m finish unknown completed --tokens 10
m show known
m show unknown
```

**Ожидается.** Итог `known` равен 22. У этапа `impl` и в сумме `unknown` хранится `null`. В дашборде полнота расхода различает эти прогоны, а неизвестную сумму нельзя принять за ноль. **Восстановление.** Выйди из оболочки.

## TC-05 · Отпечаток и версия каждого прогона

**AC-04.** Роль оркестратора. Предусловие — копия без метаданных Git. Сравни снимки до и после изменения инструкции и номера версии.

```bash
m version > "$CASE_DIR/version-before.json"
m start before light
m show before > "$CASE_DIR/run-before.json"
printf '\n<!-- pipe001-manual -->\n' >> pipeline/AGENTS.md
m start edited light
m show edited
printf '1.0.1\n' > pipeline/VERSION
m start upgraded light
m show upgraded
m version
m show before > "$CASE_DIR/run-before-after.json"
cmp "$CASE_DIR/run-before.json" "$CASE_DIR/run-before-after.json"
```

**Ожидается.** `before` и `edited` используют `1.0.0` с разными SHA-256. `upgraded` использует `1.0.1`, что подтверждает и `version`. В снимках есть разрешённые параметры профилей. Недоступный Git SHA равен `null`. `cmp` подтверждает неизменность первого снимка. **Восстановление.** Выйди из оболочки.

## TC-06 · Повторы, конкуренция, отказ и приватность

**AC-05.** Роль оркестратора. Предусловие — пустой журнал. Проверь повторы, попытку записать лишнее поле, отказ атомарной замены и чтение после появления повреждённого файла.

```bash
m start storage standard
m event storage review review_finding
cp .metrics/runs/storage.json "$CASE_DIR/before.json"
m event storage review review_finding
if m event storage review defect; then echo 'FAIL conflict'; fi
if m start ../bad light; then echo 'FAIL path'; fi
if m start extra light --note fictitious-note; then echo 'FAIL field'; fi
cmp "$CASE_DIR/before.json" .metrics/runs/storage.json
m event storage parallel_1 review_confirmed & p1=$!
m event storage parallel_2 mr & p2=$!
wait "$p1"
first_status=$?
wait "$p2"
second_status=$?
test "$first_status" -eq 0 && test "$second_status" -eq 0
m show storage
cp .metrics/runs/storage.json "$CASE_DIR/before-fault.json"
python3 - <<'PY'
import os
from pathlib import Path
import runpy
import sys
from unittest.mock import patch

original_replace = os.replace
replacement_attempted = False

def fail_run_replace(source, target, *args, **kwargs):
    global replacement_attempted
    if Path(target).name == "storage.json":
        replacement_attempted = True
        raise OSError("fictitious atomic replace failure")
    return original_replace(source, target, *args, **kwargs)

sys.argv = ["pipeline/metrics.py", "event", "storage", "fault", "mr"]
failed = False
with patch("os.replace", side_effect=fail_run_replace):
    try:
        runpy.run_path(sys.argv[0], run_name="__main__")
    except SystemExit as error:
        failed = bool(error.code)
    except OSError:
        failed = True
if not replacement_attempted or not failed:
    raise SystemExit("FAIL expected an error during storage.json replacement")
PY
cmp "$CASE_DIR/before-fault.json" .metrics/runs/storage.json
printf '{invalid\n' > .metrics/runs/corrupt.json
m report
m show storage
cat .gitignore
```

**Ожидается.** Ошибочные команды возвращают ненулевой статус, а точный повтор события сохраняет JSON побайтно. Обе параллельные команды успешны, оба события видны по одному разу. При подменённом отказе записи исходный JSON цел и событие `fault` отсутствует. Отчёт отмечает повреждённую запись и сохраняет читаемую историю. Проверь, что правила `.gitignore` покрывают `.metrics/` и каждый генерируемый отчёт и что JSON состоит из поддерживаемых полей. **Восстановление.** Выйди из оболочки.

## TC-07 · Локальный дашборд и фильтры

**AC-03, AC-06.** Роль владельца проекта. Предусловие — пустой журнал и браузер без сети. Сгенерируй пустой отчёт, затем создай три прогона и обнови страницу.

```bash
m report
```

Открой `dashboard.html` из временной копии. Убедись, что есть подсказка для первого запуска и размер выборки равен нулю. Затем выполни команды.

```bash
m start board_a light
m begin board_a draft orchestrator
m end board_a draft ok --tokens 4
m event board_a accepted accept_pass
m finish board_a completed --tokens 3
m start board_b standard
m event board_b defect_1 defect
m finish board_b failed
printf '1.0.1\n' > pipeline/VERSION
m start board_c light
m begin board_c draft orchestrator
m end board_c draft failed
m begin board_c draft2 orchestrator --rework
m end board_c draft2 ok --tokens 5
m finish board_c blocked
```

**Ожидается.** После перезагрузки HTML без команды `report` видны три прогона, статусы, время, качество, повтор этапа и полнота токенов. Фильтр `light` даёт два прогона, при добавлении `1.0.1` остаётся `board_c`. Открой его этапы и проверь две попытки. Сброс фильтров восстанавливает три записи. Демопример не увеличивает выборку. На ширине 360 CSS-пикселей фильтры и переход к деталям доступны. **Восстановление.** Закрой вкладку и выйди из оболочки.

## TC-08 · Принятая пара A/B и незавершённое сравнение

**AC-07.** Роль оркестратора при сборе и владельца проекта при чтении. Предусловие — пустой журнал. Запусти одинаковую вымышленную задачу в Standard. Для A используй обычную работу и приёмку со второй попытки. Для B добавь предварительное ревью тестов и успешную первую приёмку.

```bash
m start run_A standard --task task_same --experiment trial --pair pair_one --variant A
m begin run_A work coder
sleep 1
m end run_A work ok --tokens 20
m event run_A fail accept_fail
m event run_A defect_1 defect
m begin run_A work2 coder --rework
sleep 1
m end run_A work2 ok --tokens 10
m event run_A pass accept_pass
m finish run_A completed --tokens 5

m start run_B standard --task task_same --experiment trial --pair pair_one --variant B
m begin run_B test_review test_reviewer
m end run_B test_review ok --tokens 4
m begin run_B work coder
sleep 1
m end run_B work ok --tokens 16
m event run_B pass accept_pass
m finish run_B completed --tokens 5

m start lone_A standard --task task_lone --experiment trial --pair pair_two --variant A
m event lone_A pass accept_pass
m finish lone_A completed --tokens 1
m start blocked_B standard --task task_lone --experiment trial --pair pair_two --variant B
m finish blocked_B blocked
m start incomplete_A standard --task task_incomplete --experiment trial --pair pair_three --variant A
m event incomplete_A pass accept_pass
m finish incomplete_A completed --tokens 1
m report
printf '%s\n' ./*.html
```

**Ожидается.** Открой вкладку A/B в `dashboard.html#experiments`. Есть одна сравнимая принятая пара `pair_one`. Этап ревью тестов виден у B, в разнице B − A показано −1 по дефектам, −10 по токенам и разность времени по записанным длительностям. `pair_two` показана как заблокированная, `pair_three` — как неполная. Обе исключены из сравнения. Демонстрация в `pipeline/experiment-demo.html` явно обозначена как вымышленная и отделена от записанной выборки. В регламенте Full по-прежнему требует обязательного ревью. **Восстановление.** Закрой вкладку и выйди из оболочки.

## TC-09 · Регламент, учебник и восстановление

**AC-08.** Роль нового оркестратора. Предусловие — пустая история. Открой корневой `AGENTS.md`, перейди по указанным в нём путям к регламенту и `pipeline/AGENTS.md`, затем к `guide.html`. В отдельной временной копии для этого кейса выполни пример из учебника с его вымышленными данными и сравни значения в JSON и отчёте. Затем воспроизведи возобновление команды после прерывания.

```bash
m start resume_demo light
m begin resume_demo write orchestrator
m show resume_demo
bash -c 'python3 pipeline/metrics.py show resume_demo'
m begin resume_demo write orchestrator
m end resume_demo write ok --tokens 3
m event resume_demo pass accept_pass
m finish resume_demo completed --tokens 2
m show resume_demo
m version
m report
ls -l .metrics/runs/resume_demo.json dashboard.html
```

**Ожидается.** Регламент описывает сбор по каждой задаче и известные точки записи. Учебник ведёт от старта до отчёта, объясняет показатели, сравнение версий и файлы на диске. Прогон виден из новой оболочки. Точный повтор `begin` сохраняет одну попытку. Завершение даёт чистый прогон и сумму 5. JSON, HTML и снимок версии доступны локально. **Восстановление.** Закрой вкладки и выйди из оболочки.
