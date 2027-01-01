# Быстрый старт

Понадобится CPython 3.11 или новее. Скачайте на [GitHub Releases](https://github.com/vanillaimpedance/FaultWitness/releases) файл `faultwitness-0.1.1-py3-none-any.whl` и сверьте SHA-256 с контрольной суммой релиза. Откройте PowerShell в папке с ним. В чистом окружении команды работают без интернета.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-index --no-deps faultwitness-0.1.1-py3-none-any.whl
.\.venv\Scripts\python.exe -m faultwitness init demo
.\.venv\Scripts\python.exe -m faultwitness run demo --config plan.json --out evidence
.\.venv\Scripts\python.exe -m faultwitness verify evidence
.\.venv\Scripts\python.exe -m faultwitness report evidence
```

`run` вернёт **1**. Так и задумано. Продолжайте с `verify`. В примере три ошибки. Подменённый отчёт сохраняет знакомый заголовок, опоздавшая новость меняет прошлую выборку, а публикация разрешается при выполнении только одного из двух условий. Слабые тесты пропускают все три ошибки. Усиленные ловят 3 из 3.

В `evidence/report.md` видны две тройки результатов. При `PASS / MATCH / PASS` исходная версия прошла, точное утверждение упало на изменённой версии, затем исходная снова прошла. Если исходный тест уже падает, увидеть поломку полезно, но засчитывать поимку нельзя. `verify` сверяет факты и отчёт, код проекта повторно не запускает.

Для проверки только сильных тестов выполните следующую команду. Ожидается код 0.

```powershell
.\.venv\Scripts\python.exe -m faultwitness run demo --config plan.json --label strong --out evidence-strong
```

В [примере с абонементом](BOUNDARY.md) для интервала `[10, 12)` час 11 подходит обеим реализациям. В 12 доступ должен закончиться. Добавьте `self.assertFalse(active(12, 10, 12))` и сверьте место падения в обоих раундах. Сначала установите, на каком входе подмена действительно меняет ответ. Один `SURVIVED` этого не доказывает.

Указывайте новую папку вывода при каждом запуске. Для своего проекта замените список файлов, подмену и конкретный вызов проверки по [описанию конфигурации](CONFIG.md). Поддерживаются синхронные тесты `unittest` со стандартной библиотекой. Применяйте только к доверенному коду. Папка с результатами содержит исходники и журналы. [Границы изоляции](../SECURITY.md).
