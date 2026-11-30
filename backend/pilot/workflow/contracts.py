"""Machine-readable, versioned output contracts for deterministic agents."""

OUTPUTS = {
    'expediente-ingestion': ({'activities': int, 'case_source_root': str}, {}),
    'act-mapping': ({'mapped': int, 'unmapped': int, 'coverage': float}, {}),
    'cogep-rules': ({'rules_total': int, 'evaluated': int, 'procedure': (str, type(None))}, {}),
    'document-evidence': ({'documents': int, 'facts': int, 'verified': int, 'consistent_dates': int}, {}),
    'legal-retrieval': ({'rules_with_norm': int}, {'index': str, 'articles_indexed': int, 'source_hash': str}),
    'xai-explanation': ({'status': str, 'explanations': int, 'with_document_evidence': int, 'human_review_required': bool}, {}),
}


def validate_output(agent, output):
    required, optional = OUTPUTS[agent]
    if not isinstance(output, dict) or not set(required) <= set(output) or set(output) - (set(required) | set(optional)):
        raise ValueError('agent_output_contract')
    for name, value in output.items():
        expected = {**required, **optional}[name]
        types = expected if isinstance(expected, tuple) else (expected,)
        if type(value) not in types:
            raise ValueError('agent_output_type')


def output_schema(agent):
    required, optional = OUTPUTS[agent]
    names = {str: 'string', int: 'integer', float: 'number', bool: 'boolean', type(None): 'null'}
    return {'type': 'object', 'required': list(required), 'additionalProperties': False,
            'properties': {key: {'type': [names[t] for t in typ] if isinstance(typ, tuple) else names[typ]}
                           for key, typ in {**required, **optional}.items()}}
