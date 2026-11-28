"""Bounded Polish column aliases and complete resolution of supported column lists.

Aliases are activated by an actual source header, never by a row, book ID or value.
They do not constitute a general semantic matcher.
"""
import re
from table_scope import terms

# Reviewed interpretation for the outcome category used by the source tables.
# This mapping does not rewrite the question or the header displayed in an answer.
ALIASES=(('Przerwane badanie',(
    r'rezygnacj\w*\s+z\s+udział\w*',
    r'przerwani\w*\s+udział\w*',
    r'wycofani\w*\s+(?:się\s+)?z\s+(?:udział\w*|badani\w*)',
)), ('Brak wyników',(r'brak(?:u|iem)?\s+wynik\w*',)))


def clean(text):return text.strip().rstrip('?.!;').strip()


def alias_match(header,fragment,full=True):
    for canonical,patterns in ALIASES:
        if terms(header)!=terms(canonical):continue
        for pattern in patterns:
            if (re.fullmatch(pattern,clean(fragment),re.I) if full else
                re.search(r'\b'+pattern+r'\b',fragment,re.I)):
                return True
    return False


def candidates(fragment,names):
    return [c for c,label in names.items() if c!='1' and
            (terms(label)==terms(fragment) or alias_match(label,fragment))]


def requested_columns(names,query):
    available={c:label for c,label in names.items() if c!='1'}
    # Preserve the established single-column matcher, with source-bound aliases.
    selected=[c for c,label in available.items() if terms(label)<=terms(query) or alias_match(label,query,False)]
    scope=None;explicit=False
    markers=list(re.finditer(r'\bw\s+kolumn(?:ach|ie)\b',query,re.I))
    if markers:
        scope=query[markers[-1].end():];explicit=True
    elif ':' in query:
        scope=query.rsplit(':',1)[1]
    else:
        markers=list(re.finditer(r'\b(?:w\s+przypadku|dla)\b',query,re.I))
        if markers:scope=query[markers[-1].end():]
    if scope is None:return selected
    scope=scope.lstrip(' :')
    fragments=[clean(x) for x in re.split(r'\s*,\s*|\s+(?:i|oraz)\s+',scope,flags=re.I) if clean(x)]
    if not explicit and (len(fragments)<2 or not any(candidates(f,available) for f in fragments)):
        return selected
    resolved=[]
    for fragment in fragments:
        matches=candidates(fragment,available)
        if len(matches)!=1:
            raise ValueError('Unresolved or ambiguous table column selector: '+fragment+
                             '; no partial table answer generated')
        resolved.append(matches[0])
    if len(resolved)!=len(set(resolved)):
        raise ValueError('Repeated table column selector; clarify the requested list')
    # Keep source column order while requiring coverage of the complete parsed list.
    return [c for c in available if c in resolved]
