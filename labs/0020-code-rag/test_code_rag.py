"""Offline tests for the Lesson 0020 code-RAG lab.

Run with:

    python3 -m unittest test_code_rag -v
"""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout

from chunker import chunk_corpus, chunk_text_windows
from citations import Citation, EvidenceLedger
from evaluate import (
    aggregate,
    evaluate,
    evaluate_case,
    load_cases,
    matcher_matches,
    report_markdown,
)
from retrieval import (
    BaselineRetriever,
    CodeRetriever,
    Evidence,
    RetrievalHit,
    RetrievalResult,
    estimate_tokens,
)
from tokenizer import (
    expand_query,
    extract_identifiers,
    parse_stack_frames,
    split_identifier,
    tokenize,
)


BASE = os.path.dirname(os.path.abspath(__file__))
CORPUS = os.path.join(BASE, "corpus")
CASES = os.path.join(BASE, "eval_cases.json")


def _by_symbol(chunks, symbol, path_suffix=""):
    return [
        chunk for chunk in chunks
        if chunk.symbol == symbol and chunk.path.endswith(path_suffix)
    ]


class TestTokenizer(unittest.TestCase):
    def test_split_camel_case(self):
        self.assertEqual(split_identifier("maximumPoolSize"), ["maximum", "pool", "size"])

    def test_split_acronym(self):
        self.assertEqual(split_identifier("HTTPResponse"), ["http", "response"])

    def test_split_snake_case(self):
        self.assertEqual(split_identifier("connection_pool"), ["connection", "pool"])

    def test_split_hyphenated(self):
        self.assertEqual(split_identifier("maximum-pool-size"), ["maximum", "pool", "size"])

    def test_tokenize_keeps_full_identifier(self):
        tokens = tokenize("HikariPool")
        self.assertIn("hikaripool", tokens)
        self.assertIn("hikari", tokens)
        self.assertIn("pool", tokens)

    def test_tokenize_removes_stopwords(self):
        tokens = tokenize("the pool is full")
        self.assertNotIn("the", tokens)
        self.assertNotIn("is", tokens)
        self.assertIn("pool", tokens)

    def test_tokenize_numbers(self):
        self.assertIn("30000", tokenize("timeout 30000ms"))

    def test_expand_hikari(self):
        extra = expand_query("HikariPool timeout")
        self.assertIn("hikari", extra)
        self.assertIn("pool", extra)
        self.assertIn("datasource", extra)

    def test_expand_dependency(self):
        extra = expand_query("NoSuchMethodError on deploy")
        self.assertIn("dependency", extra)
        self.assertIn("classpath", extra)

    def test_parse_stack_frame(self):
        frames = parse_stack_frames(
            "at com.example.product.ProductService.enrich(ProductService.java:28)"
        )
        self.assertEqual(frames[0]["class"], "com.example.product.ProductService")
        self.assertEqual(frames[0]["method"], "enrich")
        self.assertEqual(frames[0]["file"], "ProductService.java")
        self.assertEqual(frames[0]["line"], "28")

    def test_parse_exception_method_reference(self):
        frames = parse_stack_frames(
            "NoSuchMethodError: com.example.inventory.InventoryClient.reserve(Ljava/lang/String;)V"
        )
        self.assertTrue(any(frame["method"] == "reserve" for frame in frames))

    def test_extract_identifiers(self):
        identifiers = extract_identifiers("Where is maximumPoolSize configured?")
        self.assertIn("maximumPoolSize", identifiers)

    def test_extract_backticked_identifier(self):
        identifiers = extract_identifiers("Read `spring.datasource.hikari` first")
        self.assertTrue(any("spring" in item for item in identifiers))


class TestChunker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chunks = chunk_corpus(CORPUS)

    def test_corpus_has_chunks(self):
        self.assertEqual(len(self.chunks), 77)

    def test_chunk_ids_are_unique(self):
        ids = [chunk.chunk_id for chunk in self.chunks]
        self.assertEqual(len(ids), len(set(ids)))

    def test_java_method_found(self):
        matches = _by_symbol(self.chunks, "DataSourceConfig.dataSource")
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].kind, "java_method")

    def test_java_method_span_includes_annotation(self):
        chunk = _by_symbol(self.chunks, "DataSourceConfig.dataSource")[0]
        self.assertEqual(chunk.start_line, 11)
        self.assertEqual(chunk.end_line, 19)
        self.assertTrue(chunk.text.lstrip().startswith("@Bean"))

    def test_java_class_header_has_package_and_imports(self):
        chunk = _by_symbol(self.chunks, "DataSourceConfig")[0]
        self.assertIn("package com.example.checkout;", chunk.header)
        self.assertIn("import com.zaxxer.hikari.HikariConfig;", chunk.header)

    def test_java_methods_are_brace_balanced(self):
        for chunk in self.chunks:
            if chunk.kind == "java_method":
                self.assertEqual(
                    chunk.text.count("{"),
                    chunk.text.count("}"),
                    msg=chunk.chunk_id,
                )

    def test_java_method_header_carries_class_context(self):
        chunk = _by_symbol(self.chunks, "ProductService.enrich")[0]
        self.assertIn("class ProductService", chunk.header)
        self.assertIn("private final ProductRepository repository;", chunk.header)

    def test_yaml_datasource_block(self):
        matches = [
            chunk for chunk in self.chunks
            if chunk.kind == "yaml_block"
            and chunk.symbol == "spring.datasource"
            and chunk.path.startswith("checkout-api/")
        ]
        self.assertEqual(len(matches), 1)
        self.assertIn("maximum-pool-size: 10", matches[0].text)
        self.assertIn("connection-timeout: 30000", matches[0].text)

    def test_yaml_leaf_is_not_emitted(self):
        self.assertFalse(any(chunk.symbol == "server.port" for chunk in self.chunks))

    def test_markdown_verify_section_owns_only_its_prose(self):
        matches = [
            chunk for chunk in self.chunks
            if chunk.path == "docs/runbooks/connection-pool.md" and chunk.symbol == "Verify"
        ]
        self.assertEqual(len(matches), 1)
        self.assertIn("active_connections", matches[0].text)
        self.assertNotIn("## Symptoms", matches[0].text)
        self.assertNotIn("## Mitigate", matches[0].text)

    def test_markdown_h1_does_not_swallow_subsections(self):
        matches = [
            chunk for chunk in self.chunks
            if chunk.path == "docs/runbooks/connection-pool.md"
            and chunk.symbol == "Runbook: Connection Pool Exhaustion"
        ]
        self.assertEqual(len(matches), 1)
        self.assertNotIn("## Verify", matches[0].text)

    def test_xml_dependency_blocks(self):
        versions = [chunk.symbol for chunk in self.chunks if chunk.path == "order-api/pom.xml"]
        self.assertIn("inventory-client 1.8.0", versions)
        self.assertIn("inventory-client 2.1.0", versions)

    def test_xml_properties_block(self):
        matches = [
            chunk for chunk in self.chunks
            if chunk.path == "order-api/pom.xml" and chunk.symbol == "properties"
        ]
        self.assertEqual(len(matches), 1)
        self.assertIn("inventory.client.version", matches[0].text)

    def test_text_window_overlap(self):
        text = "\n".join("line %d" % i for i in range(100))
        chunks = chunk_text_windows("dummy.txt", text, window=40, overlap=5)
        self.assertEqual(len(chunks), 3)
        self.assertEqual(chunks[0].start_line, 1)
        self.assertEqual(chunks[1].start_line, 36)
        self.assertEqual(chunks[-1].end_line, 100)

    def test_all_chunks_have_text(self):
        for chunk in self.chunks:
            self.assertTrue(chunk.text.strip(), msg=chunk.chunk_id)
            self.assertGreaterEqual(chunk.start_line, 1)
            self.assertLessEqual(chunk.start_line, chunk.end_line)


class TestIndex(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.retriever = CodeRetriever.from_corpus(CORPUS)
        cls.index = cls.retriever.index

    def test_index_size(self):
        self.assertEqual(self.index.size, 77)

    def test_rare_term_has_higher_idf(self):
        self.assertGreater(self.index.idf("hikaripool"), self.index.idf("connection"))

    def test_symbol_boost_finds_datasource_config(self):
        hits = self.index.search(tokenize("maximumPoolSize"), top_k=10)
        symbols = [chunk.symbol for chunk, _ in hits]
        self.assertIn("DataSourceConfig.dataSource", symbols)

    def test_search_is_deterministic(self):
        first = [(chunk.chunk_id, round(score, 6)) for chunk, score in self.index.search(tokenize("connection pool"), 10)]
        second = [(chunk.chunk_id, round(score, 6)) for chunk, score in self.index.search(tokenize("connection pool"), 10)]
        self.assertEqual(first, second)

    def test_empty_query_returns_empty(self):
        self.assertEqual(self.index.search([], top_k=5), [])

    def test_simple_tokenizer_does_not_split_camel_case(self):
        from index import simple_tokenize
        self.assertEqual(simple_tokenize("maximumPoolSize"), ["maximumpoolsize"])

    def test_term_coverage(self):
        chunk = _by_symbol(chunk_corpus(CORPUS), "DataSourceConfig.dataSource")[0]
        coverage = self.index.term_coverage(tokenize("maximum pool size"), chunk)
        self.assertGreater(coverage, 0.5)

    def test_stats(self):
        stats = self.index.stats()
        self.assertEqual(stats["chunks"], 77.0)
        self.assertGreater(stats["terms"], 100.0)


class TestRetrieval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.retriever = CodeRetriever.from_corpus(CORPUS)
        cls.cases = {case["id"]: case for case in load_cases(CASES)}

    def test_q01_top_hit_is_the_buggy_method(self):
        result = self.retriever.search(self.cases["Q01"]["query"], k=5)
        self.assertEqual(result.hits[0].chunk.symbol, "ProductService.enrich")

    def test_q02_file_hint_prefers_application_yml(self):
        result = self.retriever.search(self.cases["Q02"]["query"], k=5)
        self.assertTrue(result.hits[0].chunk.path.endswith("checkout-api/src/main/resources/application.yml"))
        self.assertEqual(result.diagnostics["file_filter"], "application.yml")

    def test_q03_file_hint_prefers_pom(self):
        result = self.retriever.search(self.cases["Q03"]["query"], k=5)
        self.assertEqual(result.hits[0].chunk.path, "order-api/pom.xml")
        self.assertEqual(result.hits[0].chunk.symbol, "inventory-client 1.8.0")
        self.assertEqual(result.hits[1].chunk.symbol, "inventory-client 2.1.0")

    def test_q12_abstains(self):
        result = self.retriever.search(self.cases["Q12"]["query"], k=5)
        self.assertTrue(result.no_answer)
        self.assertEqual(result.evidence, [])
        self.assertLess(result.coverage, 0.15)

    def test_evidence_ids_are_sequential(self):
        result = self.retriever.search(self.cases["Q01"]["query"], k=5)
        ids = [item.evidence_id for item in result.evidence]
        self.assertEqual(ids, ["E%d" % index for index in range(1, len(ids) + 1)])

    def test_evidence_carries_class_context(self):
        result = self.retriever.search(self.cases["Q01"]["query"], k=5)
        self.assertIn("package com.example.product;", result.evidence[0].context)

    def test_small_budget_keeps_one_whole_method(self):
        retriever = CodeRetriever.from_corpus(CORPUS, token_budget=80)
        result = retriever.search(self.cases["Q01"]["query"], k=5)
        self.assertEqual(len(result.evidence), 1)
        self.assertGreater(result.evidence[0].tokens, 80)

    def test_no_overlapping_evidence(self):
        result = self.retriever.search(self.cases["Q02"]["query"], k=5)
        for left_index, left in enumerate(result.evidence):
            for right in result.evidence[left_index + 1:]:
                if left.path == right.path:
                    self.assertTrue(
                        left.end_line < right.start_line or right.end_line < left.start_line
                    )

    def test_q13_hard_symptom_recall_but_top_is_docs(self):
        result = self.retriever.search(self.cases["Q13"]["query"], k=5)
        paths = [hit.chunk.path for hit in result.hits]
        self.assertIn("checkout-api/src/main/resources/application.yml", paths)
        self.assertTrue(result.hits[0].chunk.path.startswith("docs/"))

    def test_q14_hard_dependency_recall_through_top5(self):
        result = self.retriever.search(self.cases["Q14"]["query"], k=5)
        pom_hits = [hit for hit in result.hits if hit.chunk.path == "order-api/pom.xml"]
        self.assertGreaterEqual(len(pom_hits), 2)

    def test_file_filter_ablation_loses_q02_top1(self):
        retriever = CodeRetriever.from_corpus(CORPUS, ablate=["file_filter"])
        result = retriever.search(self.cases["Q02"]["query"], k=5)
        self.assertFalse(result.hits[0].chunk.path.endswith("application.yml"))
        self.assertEqual(result.diagnostics["file_filter"], "")

    def test_split_ablation_lowers_mrr(self):
        normal = aggregate(evaluate(load_cases(CASES), self.retriever, k=5))
        ablated = aggregate(evaluate(
            load_cases(CASES),
            CodeRetriever.from_corpus(CORPUS, ablate=["split"]),
            k=5,
        ))
        self.assertLess(ablated["mrr"], normal["mrr"])

    def test_rerank_ablation_lowers_mrr(self):
        normal = aggregate(evaluate(load_cases(CASES), self.retriever, k=5))
        ablated = aggregate(evaluate(
            load_cases(CASES),
            CodeRetriever.from_corpus(CORPUS, ablate=["rerank"]),
            k=5,
        ))
        self.assertLess(ablated["mrr"], normal["mrr"])

    def test_baseline_does_not_abstain(self):
        baseline = BaselineRetriever.from_corpus(CORPUS)
        result = baseline.search(self.cases["Q12"]["query"], k=5)
        self.assertFalse(result.no_answer)
        self.assertTrue(result.evidence)


class TestCitations(unittest.TestCase):
    def setUp(self):
        self.evidence = Evidence(
            evidence_id="E1",
            path="a/Foo.java",
            kind="java_method",
            symbol="Foo.bar",
            start_line=10,
            end_line=12,
            text="line ten\nline eleven\nline twelve",
            context="package a;",
            tokens=12,
            score=1.0,
        )
        self.ledger = EvidenceLedger([self.evidence])

    def test_valid_span(self):
        check = self.ledger.validate(Citation("E1", "a/Foo.java", 11, 11, "line eleven"))
        self.assertTrue(check.ok)
        self.assertFalse(check.support_checked)

    def test_unknown_evidence(self):
        check = self.ledger.validate(Citation("E99", "a/Foo.java", 11, 11, "line eleven"))
        self.assertIn("unknown_evidence", check.issues)

    def test_path_mismatch(self):
        check = self.ledger.validate(Citation("E1", "a/Bar.java", 11, 11, "line eleven"))
        self.assertIn("path_mismatch", check.issues)

    def test_span_out_of_bounds(self):
        check = self.ledger.validate(Citation("E1", "a/Foo.java", 13, 13, "line twelve"))
        self.assertIn("span_out_of_bounds", check.issues)

    def test_quote_not_found(self):
        check = self.ledger.validate(Citation("E1", "a/Foo.java", 11, 11, "not here"))
        self.assertIn("quote_not_found", check.issues)

    def test_empty_quote(self):
        check = self.ledger.validate(Citation("E1", "a/Foo.java", 11, 11, "   "))
        self.assertIn("empty_quote", check.issues)

    def test_whitespace_is_normalized(self):
        check = self.ledger.validate(Citation("E1", "a/Foo.java", 10, 11, "line ten   line eleven"))
        self.assertTrue(check.ok)

    def test_invalid_span_order(self):
        check = self.ledger.validate(Citation("E1", "a/Foo.java", 12, 10, "line"))
        self.assertIn("invalid_span", check.issues)

    def test_duplicate_evidence_id_raises(self):
        with self.assertRaises(ValueError):
            self.ledger.add(self.evidence)


class TestEvaluation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.retriever = CodeRetriever.from_corpus(CORPUS)
        cls.cases = load_cases(CASES)
        cls.results = evaluate(cls.cases, cls.retriever, k=5)

    def test_matcher_path_and_contains(self):
        chunk = _by_symbol(chunk_corpus(CORPUS), "ProductService.enrich")[0]
        self.assertTrue(matcher_matches(
            {"path": chunk.path, "contains": ["enrich"]}, chunk
        ))
        self.assertFalse(matcher_matches(
            {"path": chunk.path, "contains": ["not-present"]}, chunk
        ))

    def test_recall_and_mrr(self):
        chunk_a = _by_symbol(chunk_corpus(CORPUS), "ProductService.enrich")[0]
        chunk_b = _by_symbol(chunk_corpus(CORPUS), "ProductService.listProducts")[0]
        result = RetrievalResult(
            query="q",
            hits=[
                RetrievalHit(chunk=chunk_b, score=2.0, bm25=2.0),
                RetrievalHit(chunk=chunk_a, score=1.0, bm25=1.0),
            ],
            evidence=[],
            no_answer=False,
            coverage=1.0,
        )
        case = {
            "id": "X",
            "slice": "test",
            "query": "q",
            "expected": [{"path": chunk_a.path, "contains": ["skuRepository.findById"]}],
            "no_answer": False,
        }
        item = evaluate_case(case, result, k=5)
        self.assertEqual(item.recall, 1.0)
        self.assertEqual(item.mrr, 0.5)
        self.assertLess(item.ndcg, 1.0)

    def test_negative_case_passes_on_abstention(self):
        result = RetrievalResult(
            query="q", hits=[], evidence=[], no_answer=True, coverage=0.0
        )
        case = {"id": "N", "slice": "negative", "query": "q", "expected": [], "no_answer": True}
        item = evaluate_case(case, result, k=5)
        self.assertTrue(item.passed)

    def test_aggregate_counts(self):
        totals = aggregate(self.results)
        self.assertEqual(totals["cases"], 15.0)
        self.assertEqual(totals["negative"], 1.0)
        self.assertEqual(totals["positive"], 14.0)
        self.assertGreater(totals["recall_at_k"], 0.95)

    def test_candidate_beats_baseline_on_context_cost(self):
        baseline_results = evaluate(
            self.cases, BaselineRetriever.from_corpus(CORPUS), k=5
        )
        candidate = aggregate(self.results)
        baseline = aggregate(baseline_results)
        self.assertLess(candidate["avg_context_tokens"], baseline["avg_context_tokens"])

    def test_candidate_beats_baseline_on_negative(self):
        baseline_results = evaluate(
            self.cases, BaselineRetriever.from_corpus(CORPUS), k=5
        )
        self.assertEqual(aggregate(self.results)["negative_false_positives"], 0.0)
        self.assertEqual(aggregate(baseline_results)["negative_false_positives"], 1.0)

    def test_report_contains_summary(self):
        report = report_markdown(self.results, "candidate", k=5)
        self.assertIn("# Code RAG retrieval report", report)
        self.assertIn("Recall@5", report)
        self.assertIn("## Cases", report)

    def test_estimate_tokens_is_deterministic(self):
        self.assertEqual(estimate_tokens("abcd"), 1)
        self.assertEqual(estimate_tokens("a" * 40), 10)


class TestCLI(unittest.TestCase):
    def _run(self, argv):
        buffer = io.StringIO()
        from code_rag_cli import main
        with redirect_stdout(buffer):
            code = main(argv)
        return code, buffer.getvalue()

    def test_index(self):
        code, output = self._run(["index"])
        self.assertEqual(code, 0)
        self.assertIn("chunks: 77", output)

    def test_search_json(self):
        code, output = self._run([
            "search",
            "Trace: at com.example.product.ProductService.enrich(ProductService.java:28)",
            "--json",
        ])
        self.assertEqual(code, 0)
        payload = json.loads(output)
        self.assertTrue(payload["hits"])
        self.assertEqual(payload["hits"][0]["symbol"], "ProductService.enrich")

    def test_eval_writes_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "report.md")
            code, output = self._run(["eval", "--out", path])
            self.assertEqual(code, 0)
            self.assertTrue(os.path.exists(path))
            with open(path, "r", encoding="utf-8") as handle:
                report = handle.read()
            self.assertIn("# Code RAG retrieval report", report)

    def test_cite_shows_issue_codes(self):
        code, output = self._run(["cite"])
        self.assertEqual(code, 0)
        self.assertIn("unknown_evidence", output)
        self.assertIn("quote_not_found", output)
        self.assertIn("support_checked=False", output)

    def test_compare(self):
        code, output = self._run(["compare"])
        self.assertEqual(code, 0)
        self.assertIn("baseline", output)
        self.assertIn("candidate", output)


if __name__ == "__main__":
    unittest.main()
