from odoo import models, fields, api
from odoo.osv import expression

class Project(models.Model):
	_inherit = 'project.project'

	vc_projectcode = fields.Char('Project Code')
	vc_platform = fields.Many2one('velocity_composite.platform','Platform')

	@api.model
	def _name_search(self, name, args=None, operator='ilike', limit=100, name_get_uid=None):
		args = args or []
		domain = []
		if name:
			domain = ['|',('name', operator, name), ('vc_projectcode', operator, name)]
		return self._search(expression.AND([domain, args]), limit=limit, access_rights_uid=name_get_uid)

	def name_get(self):
		res = []
		for record in self:
			if record.vc_projectcode:
				res.append((record.id, "%s-%s" % (record.name, record.vc_projectcode)))
			else:
				res.append((record.id, record.name))
		return res