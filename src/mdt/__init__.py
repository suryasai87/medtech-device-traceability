"""Shared pure-PySpark library for the medallion pipeline, the job tasks and the offline tests (100 % synthetic).

udi · genealogy · spc · signals · features · dq · tokenize · jobargs (DATA-CORE) and lakebase (DATA-ADV).
The app has its own ``mdt`` package under ``app/``; ``extend_path`` lets both directories serve the one
namespace when both are on ``sys.path``.
"""
from pkgutil import extend_path

__path__ = extend_path(__path__, __name__)
