from jsonschema import Draft7Validator
from .node import Node

class SchemaValidator(Node):
    def __init__(self, name=None):
        super().__init__(name=name, endpoints=['schema','in','out'])

    async def process(self):
        schema = self.endpoint.get('schema')
        assert schema is not None
        validator = Draft7Validator(schema)

        self.endpoint['out'].clear()

        data_list = self.endpoint['in']
        while data_list:
            payload = data_list.popleft()
            errors = list(validator.iter_errors(payload))
            if not errors:
                self.endpoint['out'].append(payload)
            else:
                sL = [ f"Validation failed! Found {len(errors)} error(s):" ]
                for idx, error in enumerate(errors, 1):
                    location = list(error.path) if error.path else "Root"
                    sL.append(f"Error #{idx} at {location}: {error.message}")
                    
        await super().process()