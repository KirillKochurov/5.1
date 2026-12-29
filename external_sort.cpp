#include <fstream>
#include <sstream>
#include <string>
#include <vector>
#include <queue>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <functional>
#include <filesystem>

using namespace std;
namespace fs = std::filesystem;

struct Transaction {
    long long id;
    string date;
    double amount;
    string category;
    string description;
};

struct SortMetrics {
    double split_time_ms;
    double merge_time_ms;
    long long total_rows;
    long long output_rows;
    int temp_files_count;
    long long chunk_size;
    int success;
    char error_msg[256];
};

static bool parseLine(const string& line, Transaction& t) {
    stringstream ss(line);
    string field;
    if (!getline(ss, field, ',')) return false;
    try { t.id = stoll(field); } catch (...) { return false; }
    if (!getline(ss, t.date, ',')) return false;
    if (!getline(ss, field, ',')) return false;
    try { t.amount = stod(field); } catch (...) { return false; }
    if (!getline(ss, t.category, ',')) return false;
    if (!getline(ss, t.description, ',')) return false;
    return true;
}

static string formatLine(const Transaction& t) {
    ostringstream ss;
    ss << t.id << "," << t.date << ",";
    ss.setf(ios::fixed); ss.precision(2);
    ss << t.amount << "," << t.category << "," << t.description;
    return ss.str();
}

static bool lessBy(const Transaction& a, const Transaction& b, int key) {
    switch (key) {
        case 0: return a.id < b.id;
        case 1: return a.date < b.date;
        case 2: return a.amount < b.amount;
        case 3:
            if (a.category != b.category) return a.category < b.category;
            return a.id < b.id;
        case 4:
            if (a.description != b.description) return a.description < b.description;
            return a.id < b.id;
        default: return a.id < b.id;
    }
}

struct MergeItem {
    Transaction tx;
    int fileIndex;
    static int currentKey;
    bool operator>(const MergeItem& o) const {
        return lessBy(o.tx, tx, currentKey);
    }
};
int MergeItem::currentKey = 0;

extern "C" {

__declspec(dllexport) int externalSort(
    const char* inputPath, const char* outputPath,
    int sortKey, long long chunkSize, SortMetrics* metrics)
{
    metrics->success = 0;
    metrics->error_msg[0] = 0;
    metrics->split_time_ms = metrics->merge_time_ms = 0;
    metrics->total_rows = metrics->output_rows = 0;
    metrics->temp_files_count = 0;
    metrics->chunk_size = chunkSize;
    MergeItem::currentKey = sortKey;

    fs::path wIn(inputPath);
    ifstream in(wIn, ios::binary);
    if (!in) { strcpy(metrics->error_msg, "Cannot open input file"); return 0; }

    string header;
    getline(in, header);
    if (!header.empty() && header.back() == '\r') header.pop_back();

    // === ЭТАП 1: РАЗБИВКА ===
    auto t0 = chrono::high_resolution_clock::now();
    vector<string> tempFiles;
    vector<Transaction> buffer;
    buffer.reserve(chunkSize);
    string line;
    int fileCounter = 0;

    while (getline(in, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (line.empty()) continue;
        Transaction t;
        if (!parseLine(line, t)) continue;
        buffer.push_back(t);
        metrics->total_rows++;

        if ((long long)buffer.size() >= chunkSize) {
            sort(buffer.begin(), buffer.end(),
                 [sortKey](const Transaction& a, const Transaction& b) {
                     return lessBy(a, b, sortKey);
                 });
            string tmpPath = string(inputPath) + ".tmp" + to_string(fileCounter) + ".csv";
            fs::path wTmp(tmpPath);
            ofstream out(wTmp, ios::binary);
            if (!out) {
                snprintf(metrics->error_msg, 256, "Cannot create temp file: %s", tmpPath.c_str());
                return 0;
            }
            out << header << "\n";
            for (auto& t : buffer) out << formatLine(t) << "\n";
            out.close();
            tempFiles.push_back(tmpPath);
            buffer.clear();
            fileCounter++;
        }
    }

    if (!buffer.empty()) {
        sort(buffer.begin(), buffer.end(),
             [sortKey](const Transaction& a, const Transaction& b) {
                 return lessBy(a, b, sortKey);
             });
        string tmpPath = string(inputPath) + ".tmp" + to_string(fileCounter) + ".csv";
        fs::path wTmp(tmpPath);
        ofstream out(wTmp, ios::binary);
        out << header << "\n";
        for (auto& t : buffer) out << formatLine(t) << "\n";
        out.close();
        tempFiles.push_back(tmpPath);
    }
    in.close();

    auto t1 = chrono::high_resolution_clock::now();
    metrics->split_time_ms = chrono::duration<double, milli>(t1 - t0).count();
    metrics->temp_files_count = tempFiles.size();

    // === ЭТАП 2: K-WAY MERGE ===
    auto t2 = chrono::high_resolution_clock::now();
    vector<ifstream> inputs(tempFiles.size());
    priority_queue<MergeItem, vector<MergeItem>, greater<MergeItem>> pq;

    for (size_t i = 0; i < tempFiles.size(); i++) {
        fs::path wTmp(tempFiles[i]);
        inputs[i].open(wTmp, ios::binary);
        string h; getline(inputs[i], h);
        string ln;
        if (getline(inputs[i], ln)) {
            if (!ln.empty() && ln.back() == '\r') ln.pop_back();
            Transaction t;
            if (parseLine(ln, t)) pq.push({t, (int)i});
        }
    }

    fs::path wOut(outputPath);
    ofstream out(wOut, ios::binary);
    if (!out) { strcpy(metrics->error_msg, "Cannot create output file"); return 0; }
    out << header << "\n";

    while (!pq.empty()) {
        MergeItem top = pq.top(); pq.pop();
        out << formatLine(top.tx) << "\n";
        metrics->output_rows++;

        string ln;
        if (getline(inputs[top.fileIndex], ln)) {
            if (!ln.empty() && ln.back() == '\r') ln.pop_back();
            Transaction t;
            if (parseLine(ln, t)) pq.push({t, top.fileIndex});
        }
    }
    out.close();
    for (auto& f : inputs) f.close();

    auto t3 = chrono::high_resolution_clock::now();
    metrics->merge_time_ms = chrono::duration<double, milli>(t3 - t2).count();

    for (auto& path : tempFiles) remove(path.c_str());

    metrics->success = 1;
    return 1;
}

__declspec(dllexport) int checkSorted(const char* path, int sortKey,
                                      long long* outRows, int* outIsSorted) {
    fs::path wPath(path);
    ifstream in(wPath, ios::binary);
    if (!in) return 0;
    string header; getline(in, header);

    string line;
    Transaction prev, cur;
    bool hasPrev = false;
    *outRows = 0;
    *outIsSorted = 1;

    while (getline(in, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (line.empty()) continue;
        if (!parseLine(line, cur)) continue;
        (*outRows)++;
        if (hasPrev && lessBy(cur, prev, sortKey)) { *outIsSorted = 0; break; }
        prev = cur;
        hasPrev = true;
    }
    in.close();
    return 1;
}

__declspec(dllexport) int readHead(const char* path, int n,
                                   char* buffer, int bufferSize) {
    fs::path wPath(path);
    ifstream in(wPath, ios::binary);
    if (!in) return 0;
    string line;
    int count = 0, written = 0;
    while (getline(in, line) && count < n) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (written + (int)line.size() + 2 < bufferSize) {
            memcpy(buffer + written, line.c_str(), line.size());
            written += line.size();
            buffer[written++] = '\n';
        } else {
            break;
        }
        count++;
    }
    if (written > 0) buffer[written - 1] = 0;  // убираем последний '\n'
    else buffer[0] = 0;
    in.close();
    return written;   // возвращаем количество записанных байт
}

} // extern "C"