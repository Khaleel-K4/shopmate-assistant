"""Only the three generated PDFs shipped with the demo may enter its shared history."""

# SHA-256 of each committed ui/samples PDF. The API is installed separately from
# the UI. Tests verify that these hashes match the downloads byte for byte.
SAMPLE_NAMES = {
    "a878c2dfa685d2276ea0fa3b85a87a317ee4aa621d90b55c5cf6de8c5a2dc7d1": "invoice_01.pdf",
    "336a84f347a0065e7402332e73a59e1bf561e0dcdb8c91325df2f0bb3f59d686": "invoice_09.pdf",
    "5eb64905894e887b99f24ab2ee32be63bd71f7dac2edc80f97f40687857ba514": "invoice_17.pdf",
}
