import csv
import heapq
import os
import time


def get_key(tx, sort_key):
    if sort_key == 0:
        return (tx['id'],)
    elif sort_key == 1:
        return (tx['date'], tx['id'])
    elif sort_key == 2:
        return (tx['amount'], tx['id'])
    elif sort_key == 3:
        return (tx['category'], tx['id'])
    elif sort_key == 4:
        return (tx['description'], tx['id'])
    return (tx['id'],)


def external_sort(input_path, output_path, sort_key=0, chunk_size=200000, metrics=None):
    if metrics is None:
        metrics = {}
    metrics.update({
        'success': False,
        'split_time_ms': 0.0,
        'merge_time_ms': 0.0,
        'total_rows': 0,
        'output_rows': 0,
        'temp_files_count': 0,
        'chunk_size': chunk_size,
        'error_msg': ''
    })

    temp_files = []
    try:
        # === ЭТАП 1: РАЗБИВКА ===
        t0 = time.perf_counter()

        with open(input_path, 'r', encoding='utf-8', newline='') as f:
            reader = csv.reader(f)
            header = next(reader)
            buffer = []
            file_counter = 0

            for row in reader:
                if len(row) < 5:
                    continue
                try:
                    tx = {
                        'id': int(row[0]),
                        'date': row[1],
                        'amount': float(row[2]),
                        'category': row[3],
                        'description': row[4] if len(row) == 5 else ','.join(row[4:])
                    }
                except (ValueError, IndexError):
                    continue

                buffer.append(tx)
                metrics['total_rows'] += 1

                if len(buffer) >= chunk_size:
                    buffer.sort(key=lambda t: get_key(t, sort_key))
                    tmp_path = f"{input_path}.tmp{file_counter}.csv"
                    with open(tmp_path, 'w', encoding='utf-8', newline='') as tmp_f:
                        writer = csv.writer(tmp_f)
                        writer.writerow(header)
                        for t in buffer:
                            writer.writerow([t['id'], t['date'],
                                             f"{t['amount']:.2f}",
                                             t['category'], t['description']])
                    temp_files.append(tmp_path)
                    buffer.clear()
                    file_counter += 1

            if buffer:
                buffer.sort(key=lambda t: get_key(t, sort_key))
                tmp_path = f"{input_path}.tmp{file_counter}.csv"
                with open(tmp_path, 'w', encoding='utf-8', newline='') as tmp_f:
                    writer = csv.writer(tmp_f)
                    writer.writerow(header)
                    for t in buffer:
                        writer.writerow([t['id'], t['date'],
                                         f"{t['amount']:.2f}",
                                         t['category'], t['description']])
                temp_files.append(tmp_path)

        t1 = time.perf_counter()
        metrics['split_time_ms'] = (t1 - t0) * 1000
        metrics['temp_files_count'] = len(temp_files)

        # === ЭТАП 2: K-WAY MERGE ===
        t2 = time.perf_counter()
        readers = []
        iterators = []
        heap = []

        for i, path in enumerate(temp_files):
            f = open(path, 'r', encoding='utf-8', newline='')
            readers.append(f)
            reader = csv.reader(f)
            next(reader)
            iterators.append(reader)

            row = next(reader, None)
            if row and len(row) >= 5:
                try:
                    tx = {
                        'id': int(row[0]),
                        'date': row[1],
                        'amount': float(row[2]),
                        'category': row[3],
                        'description': row[4] if len(row) == 5 else ','.join(row[4:])
                    }
                    heapq.heappush(heap, (get_key(tx, sort_key), i, tx))
                except (ValueError, IndexError):
                    pass

        with open(output_path, 'w', encoding='utf-8', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(header)

            while heap:
                key, file_idx, tx = heapq.heappop(heap)
                writer.writerow([tx['id'], tx['date'],
                                 f"{tx['amount']:.2f}",
                                 tx['category'], tx['description']])
                metrics['output_rows'] += 1

                row = next(iterators[file_idx], None)
                if row and len(row) >= 5:
                    try:
                        next_tx = {
                            'id': int(row[0]),
                            'date': row[1],
                            'amount': float(row[2]),
                            'category': row[3],
                            'description': row[4] if len(row) == 5 else ','.join(row[4:])
                        }
                        heapq.heappush(heap, (get_key(next_tx, sort_key),
                                              file_idx, next_tx))
                    except (ValueError, IndexError):
                        pass

        for f in readers:
            f.close()

        t3 = time.perf_counter()
        metrics['merge_time_ms'] = (t3 - t2) * 1000

        for path in temp_files:
            try:
                os.remove(path)
            except OSError:
                pass

        metrics['success'] = True
        return metrics

    except Exception as e:
        metrics['error_msg'] = str(e)
        for path in temp_files:
            try:
                os.remove(path)
            except OSError:
                pass
        return metrics


def check_sorted(path, sort_key=0):
    rows = 0
    is_sorted = True
    prev_key = None
    with open(path, 'r', encoding='utf-8', newline='') as f:
        reader = csv.reader(f)
        next(reader)
        for row in reader:
            if len(row) < 5:
                continue
            try:
                tx = {
                    'id': int(row[0]),
                    'date': row[1],
                    'amount': float(row[2]),
                    'category': row[3],
                    'description': row[4] if len(row) == 5 else ','.join(row[4:])
                }
            except (ValueError, IndexError):
                continue
            key = get_key(tx, sort_key)
            if prev_key is not None and key < prev_key:
                is_sorted = False
                break
            prev_key = key
            rows += 1
    return rows, is_sorted


def read_head(path, n=10):
    lines = []
    with open(path, 'r', encoding='utf-8', newline='') as f:
        for i, line in enumerate(f):
            if i >= n:
                break
            lines.append(line.rstrip('\n\r'))
    return lines


if __name__ == "__main__":
    m = external_sort('data.csv', 'sorted.txt', sort_key=2, chunk_size=100000)
    print("Результат:", m)