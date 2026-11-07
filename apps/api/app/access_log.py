"""Keep query values out of Uvicorn access logs; runtime audit records safe metadata."""
import logging

class QueryRedactionFilter(logging.Filter):
    def filter(self,record):
        if isinstance(record.args,tuple) and len(record.args)==5 and isinstance(record.args[2],str):
            path=record.args[2]
            if '?' in path:
                args=list(record.args);args[2]=path.split('?',1)[0]+'?[query omitted]';record.args=tuple(args)
        return True


def install():
    logger=logging.getLogger('uvicorn.access')
    if not any(isinstance(f,QueryRedactionFilter) for f in logger.filters):
        logger.addFilter(QueryRedactionFilter())
