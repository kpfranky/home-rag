"""Language and source identity for Wiednik's report editions."""
from decimal import Decimal
import re

LANGUAGES = ('pl', 'en')
YEAR = re.compile(r'(?<!\d)(?:19|20)\d{2}(?!\d)')
SINGLE_BID = re.compile(r'single[- ]bid|\b(?:one|a single) bid\b|jedn\w+ ofert', re.I)
AVERAGE = {
    'pl': re.compile(r'średnia liczba oferentów[^.]*?z poziomu (\d+(?:,\d+)?) do (\d+(?:,\d+)?)', re.I),
    'en': re.compile(r'number of bidders per procedure[^.]*?from an average of '
                     r'(\d+(?:\.\d+)?) bidders to (\d+(?:\.\d+)?) bidders', re.I),
}
LOW = {
    'pl': re.compile(r'nie przekraczał 20\s*%[^.]*?\(w Finlandii, na Malcie i w Szwecji\)', re.I),
    'en': re.compile(r'below 20\s*%[^.]*?\(Finland, Malta and Sweden\)', re.I),
}
DECLINE = {
    'pl': re.compile(r'zmalał, są: Chorwacja \(po wstąpieniu do UE i wejściu na jednolity rynek\), Malta i Słowacja', re.I),
    'en': re.compile(r'decreased were Croatia, following its accession to the EU and entry into the single market, Malta and Slovakia', re.I),
}
DEFINITION = {
    'pl': ('jedno przedsiębiorstwo', 'składa ofertę', 'przyjmuje jedyną złożoną ofertę', 'unieważnia'),
    'en': ('only one company', 'submits a bid', 'accepts the only bid', 'discontinues the procedure'),
}
REFUSAL = {
    'pl': 'Brak odpowiedzi w dostarczonych źródłach.',
    'en': 'The supplied sources do not contain an answer.',
}


def language(value):
    if value not in LANGUAGES:
        raise ValueError('Language must be pl or en')
    return value


def document_language(profile):
    return language(profile.get('language', 'pl'))


def validate_sources(sources, profile):
    edition = document_language(profile)
    for source in sources:
        chunk = source['chunk']
        pages = chunk.get('page_numbers', [])
        if (source['chunk_id'] != chunk.get('chunk_id')
                or chunk.get('document_id') != profile['document_id']
                or chunk.get('source_id') != profile['document_id']
                or chunk.get('source_sha256') != profile['source_sha256']
                or chunk.get('language', edition) != edition
                or not pages or any(type(p) is not int or p < 1
                                    or p > profile.get('source_pdf_pages', p) for p in pages)):
            raise ValueError('Source content or document identity differs')


def validate_model(report, profile):
    for pin, field in (('model_id', 'model_id'), ('model_revision', 'revision')):
        if pin in profile and report.get('model', {}).get(field) != profile[pin]:
            raise ValueError('Embedding model differs from pinned profile')


def definition_question(query):
    return bool(re.search(r'\b(?:co oznacza|co to jest|what (?:does|is)|define)\b', query, re.I)
                and SINGLE_BID.search(query) and not re.search(r'\brate\b|odsetek|udział', query, re.I))


def number(value, response_language):
    text = format(value, 'f') if isinstance(value, Decimal) else str(value)
    return text.replace('.', ',') if response_language == 'pl' else text.replace(',', '.')


def evidence_summary(query, quotes, chunks, edition, response_language):
    """Render supported facts from selected quotes. Other topics stay extractive."""
    for sid, excerpts in quotes.items():
        text = ' '.join(excerpts).casefold()
        # A qualifier may be in adjacent context in the same original block.
        if set(YEAR.findall(query)) - set(YEAR.findall(chunks[sid]['text'])):
            continue
        if definition_question(query) and all(phrase in text for phrase in DEFINITION[edition]):
            return (('Tylko jedno przedsiębiorstwo składa ofertę. Zamawiający przyjmuje ją '
                     'albo kończy postępowanie.' if response_language == 'pl' else
                     'Only one company submits a bid. The contracting authority can accept it or end the procedure.')
                    + f' [{sid}]')
        if re.search(r'average number of bidders|średni\w* liczb\w* oferentów', query, re.I):
            match = AVERAGE[edition].search(text)
            values = [Decimal(number(value, 'en')) for value in match.groups()] if match else []
            if values and values[1] < values[0]:
                start, end = (number(value, response_language) for value in values)
                return (f'Średnia liczba oferentów na postępowanie spadła z {start} do {end}. [{sid}]'
                        if response_language == 'pl' else
                        f'The average number of bidders per procedure fell from {start} to {end}. [{sid}]')
        if SINGLE_BID.search(query) and re.search(r'(?<!\d)20\s*%', query) and LOW[edition].search(text):
            if response_language == 'pl':
                threshold = 'poniżej' if edition == 'en' else 'nie wyższy niż'
                return f'Udział był {threshold} 20% w Finlandii, na Malcie i w Szwecji. [{sid}]'
            threshold = 'below' if edition == 'en' else 'at most'
            return f'The share was {threshold} 20% in Finland, Malta and Sweden. [{sid}]'
        if (SINGLE_BID.search(query) and re.search(r'decreas|declin|zmala|spad', query, re.I)
                and DECLINE[edition].search(text)):
            return (('Udział spadł w Chorwacji po jej przystąpieniu do UE i wejściu na jednolity rynek, '
                     'na Malcie i na Słowacji.' if response_language == 'pl' else
                     'Single bidding decreased in Croatia after its EU accession and entry into the single market, '
                     'in Malta and in Slovakia.') + f' [{sid}]')
    return None
