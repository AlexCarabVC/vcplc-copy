'''
Created on Jun 27, 2019

@author: Zuhair Hammadi
'''
from odoo import http
import odoo
from odoo.tools import config
from contextlib import closing
import logging
import psycopg2

_logger = logging.getLogger(__name__)

original_get_session_and_dbname = http.Request._get_session_and_dbname

def _get_session_and_dbname(self):
    session, dbname = original_get_session_and_dbname(self)
    try:
        if dbname and session.uid and not self.httprequest.path.startswith('/websocket') and config.get("update_session_enabled", True):
            with closing(odoo.registry(session.db).cursor() ) as cr:            
                env = odoo.api.Environment(cr, odoo.SUPERUSER_ID, {})
                if 'ir.session' in env:
                    env['ir.session'].update_session(session, self.httprequest)
                    cr.commit()                
    
    except psycopg2.OperationalError as e:
        pass
                
    except Exception as e:
        _logger.exception(e)
    
    return session, dbname

http.Request._get_session_and_dbname = _get_session_and_dbname

