"""
企业知识库引擎
功能：
1. 文档入库（历史标书、资质文件、业绩材料、规范标准）
2. 语义检索 (RAG)
3. 资质业绩智能匹配
"""
import os
import json
import chromadb
from chromadb.config import Settings
from typing import List, Dict, Optional


class KnowledgeBase:
    """企业知识库 — 基于 ChromaDB"""

    def __init__(self, persist_dir: str = None):
        if persist_dir is None:
            persist_dir = os.path.join(os.path.dirname(__file__), "..", "data", "kb_store")
        os.makedirs(persist_dir, exist_ok=True)

        self.client = chromadb.PersistentClient(
            path=persist_dir,
            settings=Settings(anonymized_telemetry=False),
        )
        self._ensure_collections()

    def _ensure_collections(self):
        """确保核心集合存在"""
        collections = {
            "bid_docs": "历史标书/技术方案",       # 历史投标文件
            "tender_refs": "招标文件参考",          # 历史招标文件
            "qualifications": "资质/业绩/证书",     # 企业资质+人员证书+业绩
            "standards": "规范标准",               # 国标/行标/企标
            "templates": "常用模板/承诺书",          # 投标函/授权书/承诺书模板
        }
        for name, desc in collections.items():
            try:
                self.client.get_collection(name)
            except:
                self.client.create_collection(name)

    # ==============================
    # 文档入库
    # ==============================
    def add_document(self, collection: str, content: str, metadata: dict = None,
                     doc_id: str = None) -> str:
        """将文本内容添加到知识库"""
        col = self.client.get_collection(collection)

        if doc_id is None:
            import hashlib
            doc_id = hashlib.md5(content.encode()).hexdigest()[:12]

        if metadata is None:
            metadata = {}

        # 按段落分块（每块 <= 1000字）
        chunks = self._split_text(content, max_chars=800)
        ids = []
        for i, chunk in enumerate(chunks):
            chunk_id = f"{doc_id}_{i}"
            col.add(
                documents=[chunk],
                metadatas=[{**metadata, "chunk": i, "total_chunks": len(chunks)}],
                ids=[chunk_id],
            )
            ids.append(chunk_id)

        print(f"  KB: [{collection}] 入库 {doc_id[:20]}... ({len(chunks)} chunks)")
        return doc_id

    def add_file(self, collection: str, filepath: str, metadata: dict = None):
        """从文件路径读取并入库"""
        ext = os.path.splitext(filepath)[1].lower()
        content = self._read_file(filepath, ext)
        if content:
            if metadata is None:
                metadata = {}
            metadata["source_file"] = os.path.basename(filepath)
            metadata["file_type"] = ext
            return self.add_document(collection, content, metadata,
                                     doc_id=os.path.basename(filepath))
        return None

    def add_directory(self, collection: str, dirpath: str, metadata: dict = None):
        """批量导入目录下所有文档"""
        count = 0
        for root, dirs, files in os.walk(dirpath):
            for fname in files:
                fpath = os.path.join(root, fname)
                if self.add_file(collection, fpath, metadata):
                    count += 1
        return count

    # ==============================
    # 语义检索
    # ==============================
    def search(self, query: str, collection: str = "bid_docs",
               top_k: int = 5) -> List[dict]:
        """语义搜索知识库"""
        col = self.client.get_collection(collection)
        results = col.query(query_texts=[query], n_results=top_k)

        items = []
        if results["documents"] and results["documents"][0]:
            for i, doc in enumerate(results["documents"][0]):
                items.append({
                    "content": doc,
                    "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                    "distance": results["distances"][0][i] if results.get("distances") else None,
                })
        return items

    def search_all(self, query: str, top_k: int = 3) -> dict:
        """跨所有集合搜索"""
        all_results = {}
        collections = ["bid_docs", "tender_refs", "qualifications", "standards", "templates"]
        for col_name in collections:
            results = self.search(query, col_name, top_k)
            if results:
                all_results[col_name] = results
        return all_results

    # ==============================
    # 资质业绩智能匹配
    # ==============================
    def match_qualifications(self, requirements: List[str]) -> dict:
        """根据招标文件的资质要求，从知识库匹配已有资质"""
        results = {}
        for req in requirements:
            matches = self.search(req, "qualifications", top_k=3)
            if matches:
                results[req] = [{
                    "matched_content": m["content"][:200],
                    "source": m["metadata"].get("source_file", "未知"),
                } for m in matches if m.get("distance", 1) < 1.5]
        return results

    def match_similar_bids(self, project_description: str, top_k: int = 3) -> List[dict]:
        """匹配历史类似项目标书"""
        return self.search(project_description, "bid_docs", top_k)

    # ==============================
    # 工具方法
    # ==============================
    def _split_text(self, text: str, max_chars: int = 800) -> List[str]:
        """按段落分块"""
        paragraphs = text.split("\n")
        chunks = []
        current = ""
        for para in paragraphs:
            if len(current) + len(para) > max_chars and current:
                chunks.append(current.strip())
                current = para
            else:
                current += "\n" + para if current else para
        if current.strip():
            chunks.append(current.strip())
        return chunks or [text[:max_chars]]

    def _read_file(self, filepath: str, ext: str) -> Optional[str]:
        """读取不同格式文件"""
        try:
            if ext in ('.txt', '.md', '.json'):
                with open(filepath, 'r', encoding='utf-8') as f:
                    return f.read()
            elif ext == '.docx':
                from docx import Document
                doc = Document(filepath)
                return '\n'.join(p.text for p in doc.paragraphs if p.text.strip())
            elif ext == '.pdf':
                from pypdf import PdfReader
                reader = PdfReader(filepath)
                return '\n'.join(page.extract_text() or '' for page in reader.pages)
            else:
                print(f"  未支持的文件类型: {ext}")
                return None
        except Exception as e:
            print(f"  读取失败 {filepath}: {e}")
            return None

    def stats(self) -> dict:
        """知识库统计"""
        s = {}
        for col_name in ["bid_docs", "tender_refs", "qualifications", "standards", "templates"]:
            try:
                col = self.client.get_collection(col_name)
                s[col_name] = col.count()
            except:
                s[col_name] = 0
        return s


# ==============================
# CLI
# ==============================
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="企业知识库管理")
    parser.add_argument("action", choices=["add", "search", "stats", "import"])
    parser.add_argument("--collection", "-c", default="bid_docs",
                        choices=["bid_docs","tender_refs","qualifications","standards","templates"])
    parser.add_argument("--file", "-f", help="导入文件路径")
    parser.add_argument("--dir", "-d", help="导入目录路径")
    parser.add_argument("--query", "-q", help="搜索查询")
    parser.add_argument("--top", type=int, default=5)
    args = parser.parse_args()

    kb = KnowledgeBase()

    if args.action == "stats":
        s = kb.stats()
        for name, count in s.items():
            print(f"  {name}: {count} chunks")

    elif args.action == "add" and args.file:
        kb.add_file(args.collection, args.file)

    elif args.action == "import" and args.dir:
        n = kb.add_directory(args.collection, args.dir)
        print(f"  导入完成: {n} 个文件")

    elif args.action == "search" and args.query:
        results = kb.search(args.query, args.collection, args.top)
        for i, item in enumerate(results):
            print(f"\n--- Result {i+1} (dist: {item['distance']}) ---")
            print(item["content"][:300])
