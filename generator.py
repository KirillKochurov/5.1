import csv
import random
import os
import time
from datetime import datetime, timedelta

CATEGORIES = ['food', 'transport', 'entertainment', 'utilities',
              'health', 'shopping', 'travel', 'education']
DESCRIPTIONS = {
    'food':          ['Супермаркет', 'Ресторан', 'Кафе', 'Доставка еды', 'Пекарня'],
    'transport':     ['Такси', 'Метро', 'Бензин', 'Аренда авто', 'Парковка'],
    'entertainment': ['Кино', 'Концерт', 'Игры', 'Подписка', 'Книги'],
    'utilities':     ['Электричество', 'Вода', 'Интернет', 'Телефон', 'Газ'],
    'health':        ['Аптека', 'Врач', 'Спортзал', 'Анализы', 'Массаж'],
    'shopping':      ['Одежда', 'Электроника', 'Мебель', 'Косметика', 'Книги'],
    'travel':        ['Отель', 'Авиабилеты', 'Туры', 'Страховка', 'Экскурсии'],
    'education':     ['Курсы', 'Учебники', 'Семинары', 'Языки', 'Онлайн-обучение'],
}


def generate_random_date(start_year=2023, end_year=2025):
    start = datetime(start_year, 1, 1)
    end = datetime(end_year, 12, 31)
    delta = end - start
    return (start + timedelta(days=random.randint(0, delta.days))).strftime('%Y-%m-%d')


def generate_csv(filename, target_size_gb=1.1):
    target_bytes = int(target_size_gb * 1024 * 1024 * 1024)
    print(f"Генерация файла {filename} (~{target_size_gb} ГБ)...")
    start_time = time.time()
    row_count = 0

    with open(filename, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['id', 'date', 'amount', 'category', 'description'])

        while True:
            batch = []
            for _ in range(10000):
                row_count += 1
                category = random.choice(CATEGORIES)
                description = random.choice(DESCRIPTIONS[category])
                amount = round(random.uniform(50, 50000), 2)
                date = generate_random_date()
                batch.append([row_count, date, f"{amount:.2f}", category, description])

            writer.writerows(batch)
            f.flush()

            current_size = os.path.getsize(filename)
            progress = (current_size / target_bytes) * 100
            print(f"\rПрогресс: {progress:.1f}% | Строк: {row_count:,} | "
                  f"Размер: {current_size / (1024**3):.2f} ГБ", end='')

            if current_size >= target_bytes:
                break

    elapsed = time.time() - start_time
    print(f"\n\n[OK] Готово!")
    print(f"   Файл: {filename}")
    print(f"   Размер: {os.path.getsize(filename) / (1024**3):.2f} ГБ")
    print(f"   Строк: {row_count:,}")
    print(f"   Время: {elapsed:.1f} сек")


if __name__ == "__main__":
    generate_csv('data.csv', target_size_gb=1.1)