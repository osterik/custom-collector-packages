# Спецификация: `packages.py`

## 1. Назначение

`packages.py` — collector проекта `custom_exporter`, предназначенный для получения универсальных метрик о состоянии пакетных обновлений операционной системы.

Collector должен поддерживать Debian-based и RPM-based Linux-системы и публиковать одинаковый набор Prometheus-метрик независимо от используемого package manager.

Collector является самостоятельным исполняемым компонентом и вызывается главным launcher'ом:

`/opt/custom_exporter/custom_exporter.py`

Collector должен создавать собственный textfile-файл:

`/opt/node_exporter/textfile_collector/packages.prom`

Файл предназначен для чтения `node_exporter` через textfile collector.

---

## 2. Область ответственности

Collector отвечает только за:

- обновление metadata/cache package manager;
- определение количества доступных обновлений;
- определение количества доступных security updates;
- определение необходимости перезагрузки ОС;
- формирование Prometheus-метрик;
- атомарную запись файла `packages.prom`.

Collector не отвечает за:

- установку обновлений;
- автоматическую перезагрузку системы;
- отправку alert'ов;
- настройку Prometheus;
- настройку Alertmanager;
- настройку node_exporter;
- запуск по расписанию;
- управление другими collectors.

---

## 3. Расположение

Результирующий файл задаётся переменной окружения OUTPUT_DIR, которая может отсутствовать, тогда принимается по умолчанию папка `/opt/node_exporter/textfile_collector`

Имя результирующего файла должно автоматически соответствовать имени collector'а:

`packages.py` → `packages.prom`

---

## 4. Требования к среде выполнения

### Must

Collector должен:

- работать с Python `>= 3.6.8`;
- использовать только возможности Python, доступные в Python 3.6.8;
- запускаться от пользователя, имеющего права на выполнение package-manager commands и запись в textfile collector directory;
- поддерживать выполнение без интерактивного ввода;
- устанавливать locale subprocess'ов в `C`;
- иметь executable shebang:

`#!/usr/bin/env python3`

### Must not

Collector не должен:

- требовать Python выше 3.6.8;
- использовать structural pattern matching;
- использовать `subprocess` API, появившийся после Python 3.6;
- использовать сторонние Python-библиотеки как обязательную зависимость, кроме опционального `python3-apt`;
- ожидать пользовательского подтверждения;
- изменять установленный набор пакетов.

---

## 5. Поддерживаемые операционные системы

Collector должен поддерживать следующие семейства.

### Debian-based

Целевые системы:

- Debian 10;
- Debian 11;
- Debian 12;
- Ubuntu 20.04 LTS;
- Ubuntu 22.04 LTS;
- Ubuntu 24.04 LTS.

Package manager:

`APT`

### RPM-based

Целевые системы:

- CentOS 6;
- CentOS 7;
- CentOS 8;
- CentOS Stream 8;
- CentOS Stream 9.

Collector также должен по возможности работать без специальных изменений на совместимых RPM-based дистрибутивах, использующих `yum` или `dnf`.

Примеры:

- RHEL;
- Rocky Linux;
- AlmaLinux;
- Oracle Linux.

Поддержка этих дополнительных систем является следствием совместимости интерфейсов package manager и не является отдельной обязательной платформенной гарантией.

---

## 6. Определение package manager

Collector должен автоматически определить package manager.

Приоритет определения:

1. `apt-get`
2. `dnf`
3. `yum`

Исключение для RPM-based систем:

если одновременно доступны `dnf` и `yum`, должен использоваться `dnf`.

Практическая логика должна быть эквивалентна:

`apt-get` available → `apt`

иначе:

`dnf` available → `dnf`

иначе:

`yum` available → `yum`

иначе collector должен завершиться с ошибкой.

Информация о выбранном package manager не должна публиковаться как Prometheus-метрика.

---

## 7. Prometheus namespace

Все метрики данного collector'а должны использовать префикс:

`node_pkg_`

Collector не должен публиковать старые варианты namespace:

- `node_apt_*`
- `node_package_*`

---

## 8. Обязательные метрики

Collector должен публиковать ровно следующий функциональный набор метрик.

### `node_pkg_upgradable_packages`

Тип:

`gauge`

Смысл:

Количество установленных пакетов, для которых доступна более новая версия.

Пример:

`node_pkg_upgradable_packages 17`

Значение:

- `0` — обновлений нет;
- `N > 0` — доступно N обновлений.

---

### `node_pkg_security_upgradable_packages`

Тип:

`gauge`

Смысл:

Количество доступных обновлений, классифицированных package manager / repository metadata как security updates.

Пример:

`node_pkg_security_upgradable_packages 3`

Если RPM repository не предоставляет пригодную security/updateinfo metadata, collector не должен создавать отдельную метрику, описывающую качество или доступность этих данных.

Collector может вернуть:

`node_pkg_security_upgradable_packages 0`

если получить security update list не удалось.

Это является осознанным ограничением данной спецификации.

---

### `node_pkg_update_success`

Тип:

`gauge`

Допустимые значения:

- `1` — обновление package metadata/cache прошло успешно;
- `0` — обновление metadata/cache завершилось ошибкой.

Пример:

`node_pkg_update_success 1`

Эта метрика описывает именно попытку refresh metadata, а не наличие обновлений.

Наличие обновлений не должно рассматриваться как ошибка.

В частности, код возврата `100` у:

- `yum check-update`;
- `dnf check-update`

должен трактоваться как нормальный результат "updates available".

---

### `node_pkg_reboot_required`

Тип:

`gauge`

Допустимые значения:

- `0` — reboot не требуется;
- `1` — reboot требуется.

Пример:

`node_pkg_reboot_required 1`

Collector не должен публиковать метрику, описывающую метод или надёжность определения reboot.

---

### `node_pkg_metrics_timestamp_seconds`

Тип:

`gauge`

Значение:

Unix timestamp времени успешного формирования текущего набора метрик.

Пример:

`node_pkg_metrics_timestamp_seconds 1787300000`

Эта метрика предназначена для определения stale collector output.

---

## 9. Формат результата

`packages.prom` должен быть валидным Prometheus text exposition file.

Для каждой метрики должны присутствовать:

- `HELP`;
- `TYPE`;
- значение.

Пример структуры:

```text
# HELP node_pkg_upgradable_packages Number of packages that can be upgraded.
# TYPE node_pkg_upgradable_packages gauge
node_pkg_upgradable_packages 17

# HELP node_pkg_security_upgradable_packages Number of security packages that can be upgraded.
# TYPE node_pkg_security_upgradable_packages gauge
node_pkg_security_upgradable_packages 3

# HELP node_pkg_update_success Whether the last package metadata update succeeded.
# TYPE node_pkg_update_success gauge
node_pkg_update_success 1

# HELP node_pkg_reboot_required Whether the system requires a reboot.
# TYPE node_pkg_reboot_required gauge
node_pkg_reboot_required 1

# HELP node_pkg_metrics_timestamp_seconds Unix timestamp when package metrics were generated.
# TYPE node_pkg_metrics_timestamp_seconds gauge
node_pkg_metrics_timestamp_seconds 1787300000
```

Метрики данного collector'а не должны иметь labels.

---

## 10. APT: обновление metadata

Для APT collector должен выполнить логический эквивалент:

`apt-get update -qq`

Команда должна иметь timeout.

Рекомендуемый timeout:

`600 секунд`

Если command возвращает `0`:

`node_pkg_update_success = 1`

При любом другом exit code:

`node_pkg_update_success = 0`

Ошибка `apt-get update` не должна сама по себе прекращать сбор оставшихся метрик, если package cache всё ещё может быть прочитан.

---

## 11. APT: определение количества обновлений

Предпочтительный механизм:

Python module `apt` из пакета `python3-apt`.

Collector должен перебрать package cache и учитывать пакет, если:

`package.is_upgradable == True`

Каждый package должен учитываться один раз.

Если `python3-apt` недоступен, collector должен использовать CLI fallback.

Fallback должен использовать логический эквивалент:

`apt list --upgradable`

Служебные строки, например:

`Listing...`

не должны учитываться как packages.

---

## 12. APT: security updates

При использовании `python3-apt` security update определяется по origin candidate version.

Если хотя бы одно поле repository origin содержит строку:

`security`

без учёта регистра, пакет считается security update.

Проверяемые поля могут включать:

- archive;
- label;
- origin;
- site;
- component.

Один package должен увеличивать security counter максимум на `1`.

Если используется CLI fallback, collector должен попытаться определить security updates через simulation APT upgrade.

---

## 13. APT: reboot detection

На Debian/Ubuntu reboot считается необходимым, если существует хотя бы один из файлов:

`/run/reboot-required`

или:

`/var/run/reboot-required`

Если файл существует:

`node_pkg_reboot_required = 1`

иначе:

`node_pkg_reboot_required = 0`

---

## 14. RPM: refresh metadata

Для DNF должен использоваться логический эквивалент:

`dnf -q makecache --refresh`

Для YUM:

`yum -q makecache`

Команда должна иметь timeout.

Рекомендуемый timeout:

`600 секунд`

Успешный exit code:

`0`

означает:

`node_pkg_update_success = 1`

Другой exit code:

`node_pkg_update_success = 0`

Failure metadata refresh не должен автоматически запрещать попытку получить update list из уже существующего cache.

---

## 15. RPM: количество обновлений

Для DNF:

`dnf -q check-update`

Для YUM:

`yum -q check-update`

Допустимые exit codes:

`0`

означает:

обновлений нет.

`100`

означает:

обновления доступны.

Любой другой exit code означает ошибку получения update list.

Collector должен считать уникальные package entries.

Один и тот же package не должен учитываться несколько раз из-за повторяющихся строк command output.

---

## 16. RPM: security updates

Для DNF collector должен попытаться использовать updateinfo security interface.

Предпочтительная команда:

`dnf -q updateinfo list updates security`

Допустим fallback:

`dnf -q updateinfo list security`

Для YUM аналогично:

`yum -q updateinfo list updates security`

с fallback:

`yum -q updateinfo list security`

Collector должен считать уникальные package entries.

Если получить security update list не удалось:

`node_pkg_security_upgradable_packages = 0`

Collector не должен:

- завершаться только из-за отсутствия updateinfo metadata;
- создавать дополнительную availability metric;
- публиковать информацию о качестве security classification.

---

## 17. RPM: reboot detection

Определение должно выполняться каскадно.

### Method 1 — DNF

Если доступен `dnf`, collector должен первым попытаться выполнить логический эквивалент:

`dnf -q needs-restarting -r`

Интерпретация:

- exit code `0` → reboot не нужен;
- exit code `1` → reboot нужен;
- другой результат → перейти к следующему методу.

---

### Method 2 — standalone `needs-restarting`

Если доступна команда:

`needs-restarting`

collector должен попытаться выполнить:

`needs-restarting -r`

Интерпретация:

- exit code `0` → reboot не нужен;
- exit code `1` → reboot нужен.

Если используемая версия команды не поддерживает `-r`, collector должен перейти к kernel fallback.

---

### Method 3 — kernel fallback

Collector должен определить:

текущую запущенную версию kernel:

`uname -r`

и наиболее новый установленный kernel RPM.

Collector должен учитывать как минимум packages:

- `kernel-core`;
- `kernel`.

Если running kernel отличается от наиболее поздно установленного kernel:

`node_pkg_reboot_required = 1`

Иначе:

`node_pkg_reboot_required = 0`

Если installed kernel information получить невозможно, collector не должен утверждать необходимость reboot.

В таком случае:

`node_pkg_reboot_required = 0`

---

## 18. Ограничение reboot detection

Для старых RPM-based систем kernel fallback определяет только ситуацию, когда установлен новый kernel, но система продолжает работать на старом.

Он не обязан обнаруживать каждый случай, когда reboot может быть полезен после обновления:

- glibc;
- systemd;
- OpenSSL;
- low-level runtime libraries;
- hardware-related packages.

Дополнительная метрика качества определения reboot согласно требованиям проекта не публикуется.

---

## 19. Работа с subprocess

Каждая внешняя команда должна:

- иметь timeout;
- запускаться без shell;
- использовать аргументы как список;
- работать с locale `C`;
- захватывать stdout;
- захватывать stderr.

Использование:

`shell=True`

запрещено.

Это необходимо для предсказуемого parsing output и снижения риска command injection.

---

## 20. Timeout

Должны существовать два логических класса timeout.

Metadata refresh:

`600 секунд`

Обычные query operations:

`300 секунд`

Timeout любой команды не должен приводить к бесконечному зависанию collector'а.

Критическая query operation при timeout должна приводить к collector failure.

Некритическая best-effort операция может использовать fallback.

---

## 21. Атомарная запись

Collector не должен писать непосредственно в:

`packages.prom`

Сначала должен создаваться временный файл в том же filesystem и том же output directory.

Последовательность:

1. создать temporary file;
2. записать весь Prometheus output;
3. выполнить flush;
4. выполнить `fsync`;
5. установить mode `0644`;
6. выполнить atomic replace целевого файла.

Финальная операция должна использовать семантику:

`os.replace()`

Это предотвращает чтение node_exporter'ом частично записанного файла.

---

## 22. Поведение при критической ошибке

Если collector не способен достоверно получить основные данные, например:

- package manager отсутствует;
- `check-update` завершился неожиданной ошибкой;
- package cache не может быть прочитан;
- произошла необработанная ошибка parsing;

collector должен:

- вывести описание ошибки в stderr;
- завершиться с ненулевым exit code;
- не заменять предыдущий корректный `packages.prom`.

Предыдущий Prometheus-файл должен остаться доступным.

Stale состояние определяется по:

`node_pkg_metrics_timestamp_seconds`

---

## 23. Поведение при некритической ошибке

Следующие проблемы не обязательно должны приводить к collector failure:

- metadata refresh завершился ошибкой, но старый cache пригоден для чтения;
- RPM security updateinfo отсутствует;
- один reboot detection method недоступен, но доступен fallback.

В этих случаях collector должен продолжить работу насколько возможно.

---

## 24. Exit codes collector'а

`0`

означает:

Collector сформировал и атомарно опубликовал новый `packages.prom`.

`!= 0`

означает:

Новый валидный файл не был сформирован.

При exit code `!= 0` предыдущий `packages.prom`, если он существовал, должен сохраниться.

---

## 25. Logging

Нормальный успешный запуск не обязан выводить подробный log.

Ошибки должны выводиться в stderr.

Минимальный формат:

`packages: <error description>`

Например:

`packages: No supported package manager found`

или:

`packages: yum check-update failed with exit code 1`

Collector не должен писать credentials, repository secrets или другую чувствительную информацию в output.

---

## 26. Performance requirements

Collector предназначен для периодического выполнения, а не для запуска при каждом Prometheus scrape.

Collector не должен:

- создавать постоянный daemon;
- открывать network listener;
- самостоятельно обслуживать HTTP endpoint.

Network access разрешён только как естественная часть package metadata refresh через системный package manager.

Collector должен завершаться после одного цикла:

`collect → render → publish → exit`

---

## 27. Concurrency

Collector должен быть пригоден для запуска главным `custom_exporter.py` параллельно с другими collectors.

Он не должен:

- использовать глобальный shared output file;
- изменять файлы других collectors;
- зависеть от порядка запуска collectors.

Единственный принадлежащий ему output:

`/opt/node_exporter/textfile_collector/packages.prom`

---

## 28. Security requirements

Collector должен:

- не устанавливать packages;
- не удалять packages;
- не выполнять package upgrade;
- не выполнять reboot;
- не изменять repository configuration;
- не изменять APT/YUM/DNF configuration;
- не использовать shell interpolation;
- не выполнять данные, полученные из command output;
- записывать только свой Prometheus output.

---

## 29. Must not

Collector не должен публиковать:

`node_package_manager_info`

Collector не должен публиковать:

`node_pkg_security_update_info_available`

Collector не должен публиковать:

`node_reboot_check_info`

Collector не должен добавлять labels с package manager.

Collector не должен раскрывать:

- имя package manager;
- выбранный reboot detection method;
- качество определения security updates;
- качество определения reboot requirement.

---

## 30. Acceptance scenarios

### Scenario: Debian без обновлений

Given:

- используется Debian;
- `apt-get update` успешен;
- upgradable packages отсутствуют;
- `/run/reboot-required` отсутствует.

Then:

`node_pkg_upgradable_packages 0`

`node_pkg_security_upgradable_packages 0`

`node_pkg_update_success 1`

`node_pkg_reboot_required 0`

---

### Scenario: Ubuntu с security updates

Given:

- используется Ubuntu;
- доступны 12 package updates;
- из них 4 security updates;
- reboot-required file существует.

Then:

`node_pkg_upgradable_packages 12`

`node_pkg_security_upgradable_packages 4`

`node_pkg_update_success 1`

`node_pkg_reboot_required 1`

---

### Scenario: APT metadata refresh failed

Given:

- `apt-get update` завершился ошибкой;
- существующий APT cache всё ещё читается;
- в cache доступно 8 updates.

Then:

collector должен продолжить сбор.

Результат должен содержать:

`node_pkg_upgradable_packages 8`

`node_pkg_update_success 0`

Collector должен завершиться успешно, если остальные обязательные данные получены.

---

### Scenario: DNF updates available

Given:

`dnf check-update`

возвращает exit code:

`100`

и содержит 7 package entries.

Then:

collector не должен считать command failed.

Результат:

`node_pkg_upgradable_packages 7`

---

### Scenario: YUM check-update failed

Given:

`yum check-update`

возвращает exit code:

`1`

Then:

collector должен завершиться с ненулевым exit code.

Предыдущий:

`packages.prom`

не должен быть заменён.

---

### Scenario: RPM security metadata отсутствует

Given:

- `check-update` успешно определил 10 updates;
- `yum updateinfo ... security` недоступен или завершается ошибкой.

Then:

collector должен продолжить работу.

Результат:

`node_pkg_upgradable_packages 10`

`node_pkg_security_upgradable_packages 0`

Отдельная метрика availability не должна создаваться.

---

### Scenario: RPM reboot через needs-restarting

Given:

`needs-restarting -r`

возвращает:

`1`

Then:

`node_pkg_reboot_required 1`

---

### Scenario: CentOS 6 без поддержки `needs-restarting -r`

Given:

- используется старая версия `needs-restarting`;
- параметр `-r` не поддерживается;
- running kernel отличается от newest installed kernel.

Then:

collector должен использовать kernel fallback.

Результат:

`node_pkg_reboot_required 1`

---

### Scenario: unsupported Linux

Given:

- отсутствуют `apt-get`;
- отсутствуют `dnf`;
- отсутствуют `yum`.

Then:

collector должен:

- завершиться с ненулевым exit code;
- вывести ошибку в stderr;
- не заменять существующий `packages.prom`.

---

### Scenario: interrupted write

Given:

node_exporter читает textfile directory одновременно с выполнением collector'а.

Then:

node_exporter должен видеть либо:

- предыдущую полную версию `packages.prom`;

либо:

- новую полную версию `packages.prom`.

Он не должен видеть частично записанный файл.

---

## 31. Проверки

Минимальный набор проверок реализации должен подтверждать:

- запуск на Python 3.6.8;
- корректное определение `apt`;
- корректный приоритет `dnf` над `yum`;
- корректную обработку exit code `100`;
- корректный parsing APT packages;
- корректный parsing RPM packages;
- отсутствие duplicate counting;
- security package counting;
- reboot-required file detection;
- `needs-restarting` behavior;
- kernel fallback;
- metadata failure behavior;
- timeout behavior;
- atomic output replacement;
- сохранение старого output при критической ошибке;
- валидность Prometheus exposition format.

---

## 32. Definition of Done

Реализация соответствует данной спецификации, если:

- работает на Python 3.6.8;
- создаёт только `packages.prom`;
- использует только namespace `node_pkg_*`;
- поддерживает APT/YUM/DNF;
- корректно различает RPM exit codes `0`, `100` и error;
- собирает total package updates;
- собирает security updates;
- определяет reboot requirement;
- не публикует package-manager metadata;
- не публикует security detection capability;
- не публикует reboot detection method/reliability;
- обновляет output атомарно;
- не уничтожает последний корректный output при критической ошибке;
- может безопасно запускаться параллельно с другими collectors;
- успешно проходит acceptance scenarios из данной спецификации.