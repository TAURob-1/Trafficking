from backend.main import ResolveRequest
obj = ResolveRequest.model_validate({'client_key':'a','objective':'Awareness','prompt':'abcdefghij','channels':['DV360'],'instructions':'X'})
print('instructions:', repr(obj.instructions))
